//! Persistent CPU bookkeeping. GPU tensors and request policy stay in vLLM.
use std::collections::HashMap;

use pyo3::exceptions::{
    PyAssertionError, PyIndexError, PyOverflowError, PyRuntimeError, PyValueError,
};
use pyo3::prelude::*;
use pyo3::types::{PyBytes, PyList};

#[derive(Debug)]
struct Block {
    ref_count: i64,
    hash: Option<Vec<u8>>,
    prev: Option<usize>,
    next: Option<usize>,
    free: bool,
}

#[derive(Debug)]
struct CacheLinks {
    prev: Option<usize>,
    next: Option<usize>,
}

#[derive(Debug)]
struct OrderedDuplicates {
    links: HashMap<usize, CacheLinks>,
    head: Option<usize>,
    tail: Option<usize>,
}

impl OrderedDuplicates {
    fn new(first: usize) -> Self {
        let mut links = HashMap::with_capacity(2);
        links.insert(
            first,
            CacheLinks {
                prev: None,
                next: None,
            },
        );
        Self {
            links,
            head: Some(first),
            tail: Some(first),
        }
    }

    fn insert(&mut self, id: usize) {
        // Replacing an existing Python dict value does not move its position.
        if self.links.contains_key(&id) {
            return;
        }
        if let Some(tail) = self.tail {
            self.links.get_mut(&tail).expect("cached tail exists").next = Some(id);
        } else {
            self.head = Some(id);
        }
        self.links.insert(
            id,
            CacheLinks {
                prev: self.tail,
                next: None,
            },
        );
        self.tail = Some(id);
    }

    fn remove(&mut self, id: usize) -> bool {
        let Some(links) = self.links.remove(&id) else {
            return false;
        };
        if let Some(prev) = links.prev {
            self.links
                .get_mut(&prev)
                .expect("cached previous exists")
                .next = links.next;
        } else {
            self.head = links.next;
        }
        if let Some(next) = links.next {
            self.links.get_mut(&next).expect("cached next exists").prev = links.prev;
        } else {
            self.tail = links.prev;
        }
        true
    }

    fn ids(&self) -> Vec<usize> {
        let mut ids = Vec::with_capacity(self.links.len());
        let mut current = self.head;
        while let Some(id) = current {
            ids.push(id);
            current = self.links[&id].next;
        }
        ids
    }
}

#[derive(Debug)]
enum CachedBlocks {
    // The common one-block case needs no separate Vec/map allocation.
    Single(usize),
    // Box keeps the common outer-map value small. Allocate only on duplicates.
    Expanded(Box<OrderedDuplicates>),
}

impl CachedBlocks {
    fn first(&self) -> Option<usize> {
        match self {
            Self::Single(id) => Some(*id),
            Self::Expanded(blocks) => blocks.head,
        }
    }

    fn insert(&mut self, id: usize) {
        match self {
            Self::Single(first) => {
                let mut blocks = OrderedDuplicates::new(*first);
                blocks.insert(id);
                *self = Self::Expanded(Box::new(blocks));
            }
            Self::Expanded(blocks) => blocks.insert(id),
        }
    }

    fn ids(&self) -> Vec<usize> {
        match self {
            Self::Single(id) => vec![*id],
            Self::Expanded(blocks) => blocks.ids(),
        }
    }

    fn expanded(&self) -> bool {
        matches!(self, Self::Expanded(_))
    }
}

#[pyclass(module = "_rust_kv_cache")]
struct NativeBlockPool {
    blocks: Vec<Block>,
    head: Option<usize>,
    tail: Option<usize>,
    free_count: usize,
    enable_caching: bool,
    cache: HashMap<Vec<u8>, CachedBlocks>,
    // Reused batch-validation workspace. Only `blocks` owns live counts.
    pending_counts: Vec<Option<i64>>,
    pending_occurrences: Vec<usize>,
    pending_ids: Vec<usize>,
    // Prefix lookups reuse one temporary packed key instead of allocating one
    // owned Vec for each hash visited. It is not authoritative cache state.
    lookup_key: Vec<u8>,
}

impl NativeBlockPool {
    fn check_id(&self, id: usize) -> PyResult<()> {
        if id >= self.blocks.len() {
            return Err(PyIndexError::new_err(format!("Invalid block_id {id}")));
        }
        Ok(())
    }

    fn check_ids(&self, ids: &[usize]) -> PyResult<()> {
        for &id in ids {
            self.check_id(id)?;
        }
        Ok(())
    }

    // The caller validates membership before changing any links.
    fn unlink(&mut self, id: usize) {
        let prev = self.blocks[id].prev;
        let next = self.blocks[id].next;
        if let Some(prev) = prev {
            self.blocks[prev].next = next;
        } else {
            self.head = next;
        }
        if let Some(next) = next {
            self.blocks[next].prev = prev;
        } else {
            self.tail = prev;
        }
        self.blocks[id].prev = None;
        self.blocks[id].next = None;
        self.blocks[id].free = false;
        self.free_count -= 1;
    }

    fn append_id(&mut self, id: usize) {
        self.blocks[id].prev = self.tail;
        self.blocks[id].next = None;
        self.blocks[id].free = true;
        if let Some(tail) = self.tail {
            self.blocks[tail].next = Some(id);
        } else {
            self.head = Some(id);
        }
        self.tail = Some(id);
        self.free_count += 1;
    }

    fn first_ids(&self, count: usize) -> PyResult<Vec<usize>> {
        if count > self.free_count {
            return Err(PyValueError::new_err(format!(
                "Cannot get {count} free blocks from the pool"
            )));
        }
        let mut result = Vec::with_capacity(count);
        let mut current = self.head;
        for _ in 0..count {
            let id = current.ok_or_else(|| PyRuntimeError::new_err("Broken free list"))?;
            result.push(id);
            current = self.blocks[id].next;
        }
        Ok(result)
    }

    fn cache_insert_id(&mut self, key: Vec<u8>, id: usize) {
        self.cache
            .entry(key)
            .and_modify(|entry| entry.insert(id))
            .or_insert(CachedBlocks::Single(id));
    }

    fn cache_pop_id(&mut self, key: &[u8], id: usize) -> Option<usize> {
        let entry = self.cache.get_mut(key)?;
        let empty = match entry {
            CachedBlocks::Single(first) if *first == id => true,
            CachedBlocks::Single(_) => return None,
            CachedBlocks::Expanded(blocks) => {
                if !blocks.remove(id) {
                    return None;
                }
                blocks.links.is_empty()
            }
        };
        if empty {
            self.cache.remove(key);
        }
        Some(id)
    }

    fn evict_id(&mut self, id: usize) -> Option<Vec<u8>> {
        let key = self.blocks[id].hash.take()?;
        if self.cache_pop_id(&key, id).is_some() {
            Some(key)
        } else {
            // Upstream leaves metadata intact when its map entry is missing.
            self.blocks[id].hash = Some(key);
            None
        }
    }

    fn packed_key(hash: &[u8], group: u32) -> Vec<u8> {
        let mut key = Vec::with_capacity(hash.len() + 4);
        key.extend_from_slice(hash);
        key.extend_from_slice(&group.to_be_bytes());
        key
    }

    fn clear_pending(&mut self) {
        for id in self.pending_ids.drain(..) {
            self.pending_counts[id] = None;
            self.pending_occurrences[id] = 0;
        }
    }

    fn checked_counts(&mut self, ids: &[usize], increment: bool) -> PyResult<()> {
        self.clear_pending();
        self.check_ids(ids)?;
        for &id in ids {
            let current = self.pending_counts[id].unwrap_or(self.blocks[id].ref_count);
            let next = if increment {
                current.checked_add(1)
            } else {
                current.checked_sub(1)
            }
            .ok_or_else(|| PyOverflowError::new_err("Block reference count exceeds i64"))?;
            // Null-block counts are deliberately not maintained by upstream.
            if id != 0 && next < 0 {
                return Err(PyValueError::new_err(
                    "Block reference count would become negative",
                ));
            }
            if self.pending_counts[id].is_none() {
                self.pending_ids.push(id);
            }
            self.pending_counts[id] = Some(next);
            self.pending_occurrences[id] += 1;
        }
        Ok(())
    }

    fn unique_ids(&mut self, ids: &[usize], skip_null: bool) -> PyResult<bool> {
        self.clear_pending();
        self.check_ids(ids)?;
        for &id in ids {
            if skip_null && id == 0 {
                continue;
            }
            if self.pending_counts[id].is_some() {
                return Ok(false);
            }
            self.pending_ids.push(id);
            self.pending_counts[id] = Some(0);
        }
        Ok(true)
    }
}

#[pymethods]
impl NativeBlockPool {
    #[new]
    #[pyo3(signature = (num_blocks, enable_caching = true))]
    fn new(num_blocks: usize, enable_caching: bool) -> PyResult<Self> {
        if num_blocks == 0 {
            return Err(PyValueError::new_err(
                "num_blocks must be greater than zero",
            ));
        }
        let blocks = (0..num_blocks)
            .map(|id| Block {
                ref_count: 0,
                hash: None,
                prev: if id > 1 { Some(id - 1) } else { None },
                next: if id > 0 && id + 1 < num_blocks {
                    Some(id + 1)
                } else {
                    None
                },
                free: id != 0,
            })
            .collect();
        Ok(Self {
            blocks,
            head: if num_blocks > 1 { Some(1) } else { None },
            tail: if num_blocks > 1 {
                Some(num_blocks - 1)
            } else {
                None
            },
            free_count: num_blocks - 1,
            enable_caching,
            cache: HashMap::new(),
            pending_counts: vec![None; num_blocks],
            pending_occurrences: vec![0; num_blocks],
            pending_ids: Vec::new(),
            lookup_key: Vec::with_capacity(36),
        })
    }

    fn get_new_blocks(&mut self, count: usize) -> PyResult<Vec<usize>> {
        let ids = self.first_ids(count)?;
        for &id in &ids {
            if self.blocks[id].ref_count != 0 {
                return Err(PyAssertionError::new_err(
                    "Allocated block must have ref_cnt == 0",
                ));
            }
        }
        for &id in &ids {
            self.unlink(id);
            if self.enable_caching {
                self.evict_id(id);
            }
            self.blocks[id].ref_count = 1;
        }
        Ok(ids)
    }

    // These scalar paths avoid allocating/extracting a Vec for one block.
    // The batch methods remain available and retain their complete validation.
    fn get_one_block(&mut self) -> PyResult<usize> {
        let id = self
            .head
            .ok_or_else(|| PyValueError::new_err("Cannot get 1 free blocks from the pool"))?;
        if self.blocks[id].ref_count != 0 {
            return Err(PyAssertionError::new_err(
                "Allocated block must have ref_cnt == 0",
            ));
        }
        self.unlink(id);
        if self.enable_caching {
            self.evict_id(id);
        }
        self.blocks[id].ref_count = 1;
        Ok(id)
    }

    fn touch_one(&mut self, id: usize) -> PyResult<()> {
        self.check_id(id)?;
        let current = self.blocks[id].ref_count;
        let next = current
            .checked_add(1)
            .ok_or_else(|| PyOverflowError::new_err("Block reference count exceeds i64"))?;
        if id != 0 {
            if next < 0 {
                return Err(PyValueError::new_err(
                    "Block reference count would become negative",
                ));
            }
            if current == 0 && !self.blocks[id].free {
                return Err(PyRuntimeError::new_err(
                    "Touch requires an unused block to be free",
                ));
            }
            if current == 0 {
                self.unlink(id);
            }
        }
        self.blocks[id].ref_count = next;
        Ok(())
    }

    fn free_one(&mut self, id: usize) -> PyResult<()> {
        self.check_id(id)?;
        let next = self.blocks[id]
            .ref_count
            .checked_sub(1)
            .ok_or_else(|| PyOverflowError::new_err("Block reference count exceeds i64"))?;
        if id != 0 {
            if next < 0 {
                return Err(PyValueError::new_err(
                    "Block reference count would become negative",
                ));
            }
            if next == 0 && self.blocks[id].free {
                return Err(PyValueError::new_err(
                    "A block cannot enter the free list twice",
                ));
            }
        }
        self.blocks[id].ref_count = next;
        if id != 0 && next == 0 {
            self.append_id(id);
        }
        Ok(())
    }

    fn touch(&mut self, ids: Vec<usize>) -> PyResult<()> {
        self.checked_counts(&ids, true)?;
        for &id in &self.pending_ids {
            if id != 0 && self.blocks[id].ref_count == 0 && !self.blocks[id].free {
                return Err(PyRuntimeError::new_err(
                    "Touch requires an unused block to be free",
                ));
            }
        }
        for index in 0..self.pending_ids.len() {
            let id = self.pending_ids[index];
            let value = self.pending_counts[id].expect("validated reference count");
            if id != 0 && self.blocks[id].ref_count == 0 {
                self.unlink(id);
            }
            self.blocks[id].ref_count = value;
        }
        self.clear_pending();
        Ok(())
    }

    fn free_blocks(&mut self, ids: Vec<usize>) -> PyResult<()> {
        self.checked_counts(&ids, false)?;
        for &id in &self.pending_ids {
            if id != 0 && self.pending_counts[id] == Some(0) {
                // Upstream would corrupt its linked list for this invalid input.
                if self.blocks[id].free || self.pending_occurrences[id] != 1 {
                    return Err(PyValueError::new_err(
                        "A block cannot enter the free list twice",
                    ));
                }
            }
        }
        // First-occurrence order matches the caller's eviction priority.
        for index in 0..self.pending_ids.len() {
            let id = self.pending_ids[index];
            let value = self.pending_counts[id].expect("validated reference count");
            self.blocks[id].ref_count = value;
            if id != 0 && value == 0 {
                self.append_id(id);
            }
        }
        self.clear_pending();
        Ok(())
    }

    fn cache_many(&mut self, ids: Vec<usize>, keys: Vec<Vec<u8>>) -> PyResult<()> {
        if ids.len() != keys.len() {
            return Err(PyValueError::new_err(
                "Block IDs and hashes must have equal lengths",
            ));
        }
        if !self.unique_ids(&ids, true)? {
            return Err(PyAssertionError::new_err("The block already has a hash"));
        }
        for &id in &ids {
            if id != 0 && self.blocks[id].hash.is_some() {
                return Err(PyAssertionError::new_err("The block already has a hash"));
            }
        }
        for (id, key) in ids.into_iter().zip(keys) {
            if id != 0 {
                self.blocks[id].hash = Some(key.clone());
                self.cache_insert_id(key, id);
            }
        }
        self.clear_pending();
        Ok(())
    }

    fn cache_hashes(
        &mut self,
        ids: Vec<usize>,
        hashes: Vec<Vec<u8>>,
        group_id: u32,
    ) -> PyResult<()> {
        let keys = hashes
            .iter()
            .map(|hash| Self::packed_key(hash, group_id))
            .collect();
        self.cache_many(ids, keys)
    }

    fn cache_hash_one(&mut self, id: usize, hash: &[u8], group_id: u32) -> PyResult<()> {
        self.check_id(id)?;
        if id == 0 {
            return Ok(());
        }
        if self.blocks[id].hash.is_some() {
            return Err(PyAssertionError::new_err("The block already has a hash"));
        }
        let key = Self::packed_key(hash, group_id);
        self.blocks[id].hash = Some(key.clone());
        self.cache_insert_id(key, id);
        Ok(())
    }

    #[pyo3(signature = (hash, group_id = 0))]
    fn first_cached(&self, hash: &[u8], group_id: u32) -> Option<usize> {
        let key = Self::packed_key(hash, group_id);
        self.cache.get(&key).and_then(CachedBlocks::first)
    }

    #[pyo3(signature = (hashes, max_blocks, group_id = 0))]
    fn cached_prefix_bytes(
        &mut self,
        hashes: &Bound<'_, PyList>,
        max_blocks: usize,
        group_id: u32,
    ) -> PyResult<Vec<usize>> {
        let limit = max_blocks.min(hashes.len());
        // Do not reserve a potentially large output for a first-block miss.
        let mut ids = Vec::new();
        for index in 0..limit {
            let item = hashes.get_item(index)?;
            let hash = item.cast::<PyBytes>()?;
            self.lookup_key.clear();
            self.lookup_key.extend_from_slice(hash.as_bytes());
            self.lookup_key.extend_from_slice(&group_id.to_be_bytes());
            let Some(id) = self
                .cache
                .get(self.lookup_key.as_slice())
                .and_then(CachedBlocks::first)
            else {
                break;
            };
            if ids.is_empty() {
                ids.reserve(limit);
            }
            ids.push(id);
        }
        Ok(ids)
    }

    fn get_cached_block(&self, block_hash: Vec<u8>, group_ids: Vec<u32>) -> Option<Vec<usize>> {
        let mut ids = Vec::with_capacity(group_ids.len());
        for group in group_ids {
            let key = Self::packed_key(&block_hash, group);
            ids.push(self.cache.get(&key)?.first()?);
        }
        Some(ids)
    }

    #[pyo3(signature = (hashes, max_blocks, group_id = 0))]
    fn find_cached_prefix(
        &self,
        hashes: Vec<Vec<u8>>,
        max_blocks: usize,
        group_id: u32,
    ) -> Vec<usize> {
        let mut ids = Vec::with_capacity(max_blocks.min(hashes.len()));
        for hash in hashes.iter().take(max_blocks) {
            let key = Self::packed_key(hash, group_id);
            match self.cache.get(&key).and_then(CachedBlocks::first) {
                Some(id) => ids.push(id),
                None => break,
            }
        }
        ids
    }

    fn cached_prefix(
        &self,
        hashes: Vec<Vec<u8>>,
        group_ids: Vec<u32>,
        max_blocks: usize,
    ) -> Vec<Vec<usize>> {
        let mut groups: Vec<Vec<usize>> = group_ids
            .iter()
            .map(|_| Vec::with_capacity(max_blocks.min(hashes.len())))
            .collect();
        for hash in hashes.iter().take(max_blocks) {
            let mut matched = Vec::with_capacity(group_ids.len());
            for &group in &group_ids {
                let key = Self::packed_key(hash, group);
                match self.cache.get(&key).and_then(CachedBlocks::first) {
                    Some(id) => matched.push(id),
                    None => return groups,
                }
            }
            for (group, id) in groups.iter_mut().zip(matched) {
                group.push(id);
            }
        }
        groups
    }

    fn count_evictable(&self, ids: Vec<usize>) -> PyResult<usize> {
        self.check_ids(&ids)?;
        Ok(ids
            .iter()
            .filter(|&&id| id != 0 && self.blocks[id].ref_count == 0)
            .count())
    }

    fn is_evictable(&self, id: usize) -> PyResult<bool> {
        self.check_id(id)?;
        Ok(id != 0 && self.blocks[id].ref_count == 0)
    }

    fn common_prefix_count(&self, ids: Vec<usize>, request_count: i64) -> PyResult<usize> {
        self.check_ids(&ids)?;
        Ok(ids
            .iter()
            .take_while(|&&id| self.blocks[id].ref_count == request_count)
            .count())
    }

    fn ref_counts(&self, ids: Vec<usize>) -> PyResult<Vec<i64>> {
        self.check_ids(&ids)?;
        Ok(ids.iter().map(|&id| self.blocks[id].ref_count).collect())
    }

    fn evict_blocks<'py>(
        &mut self,
        py: Python<'py>,
        ids: Vec<usize>,
    ) -> PyResult<Vec<Bound<'py, PyBytes>>> {
        self.check_ids(&ids)?;
        Ok(ids
            .into_iter()
            .filter_map(|id| self.evict_id(id))
            .map(|key| PyBytes::new(py, &key))
            .collect())
    }

    fn reset_prefix_cache(&mut self) -> bool {
        if self.free_count != self.blocks.len() - 1 {
            return false;
        }
        self.cache.clear();
        for block in &mut self.blocks {
            block.hash = None;
        }
        true
    }

    fn get_num_free_blocks(&self) -> usize {
        self.free_count
    }

    fn get_usage(&self) -> f64 {
        if self.blocks.len() == 1 {
            0.0
        } else {
            1.0 - self.free_count as f64 / (self.blocks.len() - 1) as f64
        }
    }

    fn free_ids(&self) -> PyResult<Vec<usize>> {
        self.first_ids(self.free_count)
    }

    fn ref_count(&self, id: usize) -> PyResult<i64> {
        self.check_id(id)?;
        Ok(self.blocks[id].ref_count)
    }

    fn set_ref_count(&mut self, id: usize, value: i64) -> PyResult<()> {
        self.check_id(id)?;
        if id != 0 && value < 0 {
            return Err(PyValueError::new_err(
                "Block reference count cannot be negative",
            ));
        }
        self.blocks[id].ref_count = value;
        Ok(())
    }

    fn block_hash<'py>(&self, py: Python<'py>, id: usize) -> PyResult<Option<Bound<'py, PyBytes>>> {
        self.check_id(id)?;
        Ok(self.blocks[id]
            .hash
            .as_ref()
            .map(|key| PyBytes::new(py, key)))
    }

    fn set_block_hash(&mut self, id: usize, key: Vec<u8>) -> PyResult<()> {
        self.check_id(id)?;
        if self.blocks[id].hash.is_some() {
            return Err(PyAssertionError::new_err("The block already has a hash"));
        }
        self.blocks[id].hash = Some(key);
        Ok(())
    }

    fn reset_block_hash(&mut self, id: usize) -> PyResult<()> {
        self.check_id(id)?;
        self.blocks[id].hash = None;
        Ok(())
    }

    fn is_free(&self, id: usize) -> PyResult<bool> {
        self.check_id(id)?;
        Ok(self.blocks[id].free)
    }

    fn neighbors(&self, id: usize) -> PyResult<(Option<usize>, Option<usize>)> {
        self.check_id(id)?;
        Ok((self.blocks[id].prev, self.blocks[id].next))
    }

    // Compatibility access to the queue itself does not change refcounts.
    fn popleft_n(&mut self, count: usize) -> PyResult<Vec<usize>> {
        let ids = self.first_ids(count)?;
        for &id in &ids {
            self.unlink(id);
        }
        Ok(ids)
    }

    fn append_n(&mut self, ids: Vec<usize>) -> PyResult<()> {
        if !self.unique_ids(&ids, false)? {
            return Err(PyValueError::new_err(
                "A block cannot enter the free list twice or be null",
            ));
        }
        for &id in &ids {
            if id == 0 || self.blocks[id].free {
                return Err(PyValueError::new_err(
                    "A block cannot enter the free list twice or be null",
                ));
            }
        }
        for id in ids {
            self.append_id(id);
        }
        self.clear_pending();
        Ok(())
    }

    fn remove(&mut self, id: usize) -> PyResult<()> {
        self.check_id(id)?;
        if !self.blocks[id].free {
            return Err(PyRuntimeError::new_err(
                "remove() called on an invalid block",
            ));
        }
        self.unlink(id);
        Ok(())
    }

    fn cache_get(&self, key: Vec<u8>) -> Option<usize> {
        self.cache.get(&key).and_then(CachedBlocks::first)
    }

    fn cache_insert(&mut self, key: Vec<u8>, id: usize) -> PyResult<()> {
        self.check_id(id)?;
        self.cache_insert_id(key, id);
        Ok(())
    }

    fn cache_pop(&mut self, key: Vec<u8>, id: usize) -> PyResult<Option<usize>> {
        Ok(self.cache_pop_id(&key, id))
    }

    fn cache_clear(&mut self) {
        self.cache.clear();
    }
    fn cache_len(&self) -> usize {
        self.cache.len()
    }

    fn cache_snapshot<'py>(&self, py: Python<'py>) -> Vec<(Bound<'py, PyBytes>, Vec<usize>, bool)> {
        self.cache
            .iter()
            .map(|(key, entry)| (PyBytes::new(py, key), entry.ids(), entry.expanded()))
            .collect()
    }
}

#[pymodule]
fn _rust_kv_cache(module: &Bound<'_, PyModule>) -> PyResult<()> {
    module.add_class::<NativeBlockPool>()?;
    module.add("API_VERSION", 2)?;
    module.add("__version__", env!("CARGO_PKG_VERSION"))?;
    module.add(
        "BUILD_PROFILE",
        if cfg!(debug_assertions) {
            "debug"
        } else {
            "release"
        },
    )?;
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    fn pool() -> NativeBlockPool {
        NativeBlockPool::new(6, true).unwrap()
    }

    #[test]
    fn allocation_and_reverse_release_preserve_eviction_order() {
        let mut p = pool();
        assert_eq!(p.get_new_blocks(3).unwrap(), vec![1, 2, 3]);
        p.free_blocks(vec![3, 2, 1]).unwrap();
        assert_eq!(p.free_ids().unwrap(), vec![4, 5, 3, 2, 1]);
        assert_eq!(p.get_new_blocks(5).unwrap(), vec![4, 5, 3, 2, 1]);
    }

    #[test]
    fn scalar_operations_match_single_item_batches() {
        let mut scalar = pool();
        let mut batch = pool();
        for _ in 0..50 {
            let id = scalar.get_one_block().unwrap();
            assert_eq!(batch.get_new_blocks(1).unwrap(), vec![id]);
            scalar.touch_one(id).unwrap();
            batch.touch(vec![id]).unwrap();
            scalar.free_one(id).unwrap();
            batch.free_blocks(vec![id]).unwrap();
            let hash = format!("prefix-{id}").into_bytes();
            scalar.cache_hash_one(id, &hash, 2).unwrap();
            batch.cache_hashes(vec![id], vec![hash.clone()], 2).unwrap();
            assert_eq!(scalar.first_cached(&hash, 2), Some(id));
            scalar.free_one(id).unwrap();
            batch.free_blocks(vec![id]).unwrap();
            assert_eq!(scalar.free_ids().unwrap(), batch.free_ids().unwrap());
            assert_eq!(scalar.blocks[id].ref_count, batch.blocks[id].ref_count);
            assert_eq!(scalar.blocks[id].hash, batch.blocks[id].hash);
        }
    }

    #[test]
    fn scalar_validation_preserves_state_and_null_behavior() {
        let mut p = pool();
        assert!(p.touch_one(99).is_err());
        assert!(p.free_one(1).is_err());
        assert!(p.cache_hash_one(99, b"invalid", 0).is_err());
        assert_eq!(p.free_ids().unwrap(), vec![1, 2, 3, 4, 5]);
        let id = p.get_one_block().unwrap();
        p.set_ref_count(id, i64::MAX).unwrap();
        assert!(p.touch_one(id).is_err());
        assert_eq!(p.ref_count(id).unwrap(), i64::MAX);
        p.set_ref_count(id, 1).unwrap();
        p.cache_hash_one(id, b"prefix", 0).unwrap();
        assert!(p.cache_hash_one(id, b"another", 0).is_err());
        assert_eq!(p.first_cached(b"prefix", 0), Some(id));
        assert_eq!(p.first_cached(b"another", 0), None);
        p.free_one(0).unwrap();
        assert_eq!(p.ref_count(0).unwrap(), -1);
        p.touch_one(0).unwrap();
        assert_eq!(p.ref_count(0).unwrap(), 0);
        p.cache_hash_one(0, b"null", 0).unwrap();
        assert!(p.blocks[0].hash.is_none());
        assert!(!p.is_evictable(0).unwrap());
        assert!(!p.is_evictable(id).unwrap());
        p.free_one(id).unwrap();
        assert!(p.is_evictable(id).unwrap());
        let mut null_only = NativeBlockPool::new(1, true).unwrap();
        assert!(null_only.get_one_block().is_err());
    }

    #[test]
    fn scalar_changes_after_invalid_batch_do_not_use_stale_scratch() {
        let mut p = pool();
        let id = p.get_one_block().unwrap();
        assert!(p.touch(vec![id, 99]).is_err());
        p.touch_one(id).unwrap();
        assert_eq!(p.ref_count(id).unwrap(), 2);
        p.free_blocks(vec![id]).unwrap();
        assert_eq!(p.ref_count(id).unwrap(), 1);
        p.free_one(id).unwrap();
        assert_eq!(p.free_ids().unwrap(), vec![2, 3, 4, 5, 1]);
    }

    #[test]
    fn borrowed_prefix_is_lazy_bounded_and_read_only() {
        let mut p = pool();
        p.get_new_blocks(2).unwrap();
        p.cache_hash_one(1, b"a", 4).unwrap();
        p.cache_hash_one(2, b"a-longer-hash", 4).unwrap();
        let before_free = p.free_ids().unwrap();
        let before_counts: Vec<_> = p.blocks.iter().map(|block| block.ref_count).collect();
        Python::initialize();
        Python::attach(|py| {
            let hashes = PyList::new(
                py,
                [PyBytes::new(py, b"a"), PyBytes::new(py, b"a-longer-hash")],
            )
            .unwrap();
            assert_eq!(p.cached_prefix_bytes(&hashes, 99, 4).unwrap(), vec![1, 2]);
            assert_eq!(p.cached_prefix_bytes(&hashes, 1, 4).unwrap(), vec![1]);
            assert!(p.cached_prefix_bytes(&hashes, 0, 4).unwrap().is_empty());
            assert!(p.cached_prefix_bytes(&hashes, 99, 0).unwrap().is_empty());

            let miss_then_invalid = PyList::empty(py);
            miss_then_invalid
                .append(PyBytes::new(py, b"missing"))
                .unwrap();
            miss_then_invalid.append("not bytes").unwrap();
            assert!(
                p.cached_prefix_bytes(&miss_then_invalid, 2, 4)
                    .unwrap()
                    .is_empty()
            );

            let hit_then_invalid = PyList::empty(py);
            hit_then_invalid.append(PyBytes::new(py, b"a")).unwrap();
            hit_then_invalid.append("not bytes").unwrap();
            assert_eq!(
                p.cached_prefix_bytes(&hit_then_invalid, 1, 4).unwrap(),
                vec![1]
            );
            let error = p.cached_prefix_bytes(&hit_then_invalid, 2, 4).unwrap_err();
            assert!(error.is_instance_of::<pyo3::exceptions::PyTypeError>(py));
            assert_eq!(p.cached_prefix_bytes(&hashes, 2, 4).unwrap(), vec![1, 2]);
        });
        assert_eq!(p.free_ids().unwrap(), before_free);
        assert_eq!(
            p.blocks
                .iter()
                .map(|block| block.ref_count)
                .collect::<Vec<_>>(),
            before_counts
        );
        assert_eq!(p.cache_len(), 2);
        assert_eq!(p.first_cached(b"a", 4), Some(1));
        assert_eq!(p.first_cached(b"a-longer-hash", 4), Some(2));
    }

    #[test]
    fn eviction_reuses_hash_buffer_and_restores_missing_map_metadata() {
        let mut p = pool();
        let id = p.get_one_block().unwrap();
        p.cache_hash_one(id, b"cached", 0).unwrap();
        let key = p.blocks[id].hash.as_ref().unwrap().clone();
        p.cache_pop_id(&key, id);
        assert!(p.evict_id(id).is_none());
        assert_eq!(p.blocks[id].hash.as_ref(), Some(&key));
        p.cache_insert_id(key.clone(), id);
        assert_eq!(p.evict_id(id), Some(key));
        assert!(p.blocks[id].hash.is_none());
        assert_eq!(p.cache_len(), 0);
    }

    #[test]
    fn exhaustion_and_invalid_batches_do_not_partially_mutate() {
        let mut p = pool();
        assert!(p.get_new_blocks(6).is_err());
        assert_eq!(p.free_count, 5);
        p.get_new_blocks(2).unwrap();
        assert!(p.free_blocks(vec![1, 99]).is_err());
        assert_eq!(p.ref_count(1).unwrap(), 1);
        assert_eq!(p.free_ids().unwrap(), vec![3, 4, 5]);
        assert!(p.touch(vec![3, 99]).is_err());
        assert_eq!(p.ref_count(3).unwrap(), 0);
    }

    #[test]
    fn shared_blocks_only_rejoin_free_list_at_zero() {
        let mut p = pool();
        p.get_new_blocks(1).unwrap();
        p.touch(vec![1, 1]).unwrap();
        assert_eq!(p.ref_count(1).unwrap(), 3);
        p.free_blocks(vec![1]).unwrap();
        assert_eq!(p.free_count, 4);
        p.free_blocks(vec![1]).unwrap();
        p.free_blocks(vec![1]).unwrap();
        assert_eq!(p.free_ids().unwrap(), vec![2, 3, 4, 5, 1]);
        assert!(p.free_blocks(vec![1]).is_err());
    }

    #[test]
    fn touch_unlinks_a_middle_free_block_in_constant_time() {
        let mut p = pool();
        p.touch(vec![3]).unwrap();
        assert_eq!(p.free_ids().unwrap(), vec![1, 2, 4, 5]);
        p.free_blocks(vec![3]).unwrap();
        assert_eq!(p.free_ids().unwrap(), vec![1, 2, 4, 5, 3]);
    }

    #[test]
    fn duplicate_hashes_preserve_first_inserted_block() {
        let mut p = pool();
        let key = NativeBlockPool::packed_key(b"prefix", 0);
        p.get_new_blocks(3).unwrap();
        p.cache_many(vec![3, 1, 2], vec![key.clone(); 3]).unwrap();
        assert_eq!(p.cache_get(key.clone()), Some(3));
        assert_eq!(p.cache_pop(key.clone(), 99).unwrap(), None);
        assert_eq!(p.cache_pop(key.clone(), 4).unwrap(), None);
        assert_eq!(p.cache_pop(key.clone(), 3).unwrap(), Some(3));
        assert_eq!(p.cache_get(key.clone()), Some(1));
        p.cache_pop(key.clone(), 1).unwrap();
        assert!(p.cache[&key].expanded());
        assert_eq!(p.cache[&key].ids(), vec![2]);
    }

    #[test]
    fn duplicate_map_preserves_expansion_and_reinsertion_order() {
        let mut p = pool();
        let key = NativeBlockPool::packed_key(b"duplicate", 0);
        p.cache_insert_id(key.clone(), 3);
        assert!(!p.cache[&key].expanded());
        p.cache_insert_id(key.clone(), 3);
        assert!(p.cache[&key].expanded());
        assert_eq!(p.cache[&key].ids(), vec![3]);
        p.cache_insert_id(key.clone(), 1);
        p.cache_insert_id(key.clone(), 3);
        assert_eq!(p.cache[&key].ids(), vec![3, 1]);
        p.cache_pop_id(&key, 3);
        assert!(p.cache[&key].expanded());
        p.cache_insert_id(key.clone(), 3);
        assert_eq!(p.cache[&key].ids(), vec![1, 3]);
        p.cache_pop_id(&key, 1);
        p.cache_pop_id(&key, 3);
        assert!(!p.cache.contains_key(&key));
        p.cache_insert_id(key.clone(), 2);
        assert!(!p.cache[&key].expanded());
    }

    #[test]
    fn randomized_duplicate_evictions_match_ordered_reference() {
        let mut p = NativeBlockPool::new(65, true).unwrap();
        let key = NativeBlockPool::packed_key(b"duplicate", 0);
        let initial = p.get_new_blocks(64).unwrap();
        p.cache_many(initial.clone(), vec![key.clone(); 64])
            .unwrap();
        p.free_blocks(initial.clone()).unwrap();
        let mut expected = initial;
        let mut seed = 263u64;
        for _ in 0..10_000 {
            seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
            // Access a cached block from the middle, changing free-list order
            // without changing duplicate insertion order.
            let hit = ((seed >> 32) as usize % 64) + 1;
            p.touch(vec![hit]).unwrap();
            p.free_blocks(vec![hit]).unwrap();
            let count = (seed as usize % 8) + 1;
            let ids = p.get_new_blocks(count).unwrap();
            for id in &ids {
                let position = expected.iter().position(|entry| entry == id).unwrap();
                expected.remove(position);
            }
            assert_eq!(p.cache[&key].ids(), expected);
            p.cache_many(ids.clone(), vec![key.clone(); count]).unwrap();
            expected.extend(&ids);
            p.free_blocks(ids).unwrap();
            assert_eq!(p.cache[&key].ids(), expected);
            assert_eq!(p.cache_get(key.clone()), expected.first().copied());
            assert_eq!(p.free_count, 64);
            if let CachedBlocks::Expanded(blocks) = &p.cache[&key] {
                assert_eq!(blocks.links.len(), expected.len());
                for (index, &id) in expected.iter().enumerate() {
                    assert_eq!(
                        blocks.links[&id].prev,
                        index.checked_sub(1).map(|i| expected[i])
                    );
                    assert_eq!(blocks.links[&id].next, expected.get(index + 1).copied());
                }
            } else {
                panic!("Duplicate cache must remain expanded");
            }
        }
    }

    #[test]
    fn reuse_evicts_hash_and_prefix_stops_at_first_miss() {
        let mut p = pool();
        let hashes = vec![b"first".to_vec(), b"second".to_vec(), b"missing".to_vec()];
        let keys = hashes[..2]
            .iter()
            .map(|hash| NativeBlockPool::packed_key(hash, 0))
            .collect();
        let ids = p.get_new_blocks(2).unwrap();
        p.cache_many(ids.clone(), keys).unwrap();
        assert_eq!(p.find_cached_prefix(hashes.clone(), 3, 0), ids);
        assert_eq!(p.get_cached_block(hashes[0].clone(), vec![0, 1]), None);
        p.free_blocks(vec![1, 2]).unwrap();
        p.get_new_blocks(5).unwrap();
        assert_eq!(p.find_cached_prefix(hashes, 3, 0), Vec::<usize>::new());
        assert!(p.blocks[1].hash.is_none());
    }

    #[test]
    fn reset_requires_all_non_null_blocks_to_be_free() {
        let mut p = pool();
        let key = NativeBlockPool::packed_key(b"hash", 7);
        p.get_new_blocks(1).unwrap();
        p.cache_many(vec![1], vec![key]).unwrap();
        assert!(!p.reset_prefix_cache());
        assert_eq!(p.cache_len(), 1);
        p.free_blocks(vec![1]).unwrap();
        assert!(p.reset_prefix_cache());
        assert_eq!(p.cache_len(), 0);
        assert!(p.blocks.iter().all(|block| block.hash.is_none()));
    }

    #[test]
    fn null_block_never_enters_free_queue_and_has_signed_count() {
        let mut p = pool();
        p.free_blocks(vec![0, 0]).unwrap();
        assert_eq!(p.ref_count(0).unwrap(), -2);
        assert_eq!(p.free_count, 5);
        p.touch(vec![0]).unwrap();
        assert_eq!(p.ref_count(0).unwrap(), -1);
        assert!(p.append_n(vec![0]).is_err());
        let mut null_only = NativeBlockPool::new(1, false).unwrap();
        assert_eq!(null_only.get_usage(), 0.0);
        assert_eq!(null_only.get_new_blocks(0).unwrap(), Vec::<usize>::new());
        assert!(null_only.get_new_blocks(1).is_err());
    }

    #[test]
    fn raw_queue_operations_do_not_change_counts() {
        let mut p = pool();
        assert_eq!(p.popleft_n(2).unwrap(), vec![1, 2]);
        assert_eq!(p.ref_count(1).unwrap(), 0);
        p.append_n(vec![2, 1]).unwrap();
        p.remove(4).unwrap();
        assert_eq!(p.free_ids().unwrap(), vec![3, 5, 2, 1]);
        assert!(!p.is_free(4).unwrap());
        assert_eq!(p.neighbors(5).unwrap(), (Some(3), Some(2)));
    }

    #[test]
    fn reference_count_overflow_is_reported_before_mutation() {
        let mut p = pool();
        p.get_new_blocks(2).unwrap();
        p.set_ref_count(2, i64::MAX).unwrap();
        assert!(p.touch(vec![1, 2]).is_err());
        assert_eq!(p.ref_count(1).unwrap(), 1);
    }

    #[test]
    fn validation_workspace_recovers_after_failed_batches() {
        let mut p = pool();
        p.get_new_blocks(3).unwrap();
        assert!(p.touch(vec![1, 99]).is_err());
        p.touch(vec![2]).unwrap();
        assert_eq!(p.ref_count(1).unwrap(), 1);
        assert_eq!(p.ref_count(2).unwrap(), 2);
        assert!(p.free_blocks(vec![1, 2, 2]).is_err());
        assert_eq!(p.ref_count(1).unwrap(), 1);
        assert_eq!(p.ref_count(2).unwrap(), 2);
        p.free_blocks(vec![1]).unwrap();
        assert_eq!(p.free_ids().unwrap(), vec![4, 5, 1]);
        assert!(p.set_ref_count(3, -1).is_err());
        assert_eq!(p.ref_count(3).unwrap(), 1);
        assert!(p.cache_many(vec![2, 2], vec![vec![1]; 2]).is_err());
        assert!(p.blocks[2].hash.is_none());
        p.cache_hashes(vec![2], vec![b"prefix".to_vec()], 4)
            .unwrap();
        assert_eq!(
            p.get_cached_block(b"prefix".to_vec(), vec![4]),
            Some(vec![2])
        );
        assert!(p.append_n(vec![3, 3]).is_err());
        assert_eq!(p.free_ids().unwrap(), vec![4, 5, 1]);
    }

    #[test]
    fn grouped_prefix_requires_every_group_and_stops_at_a_miss() {
        let mut p = pool();
        p.get_new_blocks(3).unwrap();
        p.cache_many(
            vec![1, 2, 3],
            vec![
                NativeBlockPool::packed_key(b"a", 0),
                NativeBlockPool::packed_key(b"a", 1),
                NativeBlockPool::packed_key(b"b", 0),
            ],
        )
        .unwrap();
        assert_eq!(
            p.cached_prefix(vec![b"a".to_vec(), b"b".to_vec()], vec![0, 1], 2),
            vec![vec![1], vec![2]]
        );
        assert_eq!(
            p.find_cached_prefix(vec![b"a".to_vec(), b"b".to_vec()], 1, 0),
            vec![1]
        );
    }

    #[test]
    fn long_operation_trace_matches_a_simple_queue_model() {
        use std::collections::VecDeque;
        let mut p = NativeBlockPool::new(33, false).unwrap();
        let mut free: VecDeque<usize> = (1..33).collect();
        let mut counts = vec![0i64; 33];
        let mut seed = 263u64;
        for _ in 0..10_000 {
            seed = seed.wrapping_mul(6364136223846793005).wrapping_add(1);
            let id = ((seed >> 32) as usize % 32) + 1;
            match seed % 3 {
                0 => {
                    let count = ((seed >> 16) as usize % 5).min(free.len());
                    let expected: Vec<_> = free.drain(..count).collect();
                    assert_eq!(p.get_new_blocks(count).unwrap(), expected);
                    for id in expected {
                        counts[id] = 1;
                    }
                }
                1 => {
                    p.touch(vec![id]).unwrap();
                    if counts[id] == 0 {
                        let position = free.iter().position(|&entry| entry == id).unwrap();
                        free.remove(position);
                    }
                    counts[id] += 1;
                }
                _ if counts[id] > 0 => {
                    p.free_blocks(vec![id]).unwrap();
                    counts[id] -= 1;
                    if counts[id] == 0 {
                        free.push_back(id);
                    }
                }
                _ => {}
            }
            assert_eq!(
                p.free_ids().unwrap(),
                free.iter().copied().collect::<Vec<_>>()
            );
            assert_eq!(
                p.blocks.iter().map(|b| b.ref_count).collect::<Vec<_>>(),
                counts
            );
            for (position, &id) in free.iter().enumerate() {
                assert!(p.blocks[id].free);
                assert_eq!(p.blocks[id].prev, position.checked_sub(1).map(|i| free[i]));
                assert_eq!(p.blocks[id].next, free.get(position + 1).copied());
            }
        }
    }
}
