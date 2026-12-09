use pyo3::prelude::*;

// A Python module implemented in Rust.
// The pymodule here tells PyO3 that this module
// is to be exposed to python
#[pymodule]
mod ffi_probe {
    use pyo3::buffer::{Element, PyBuffer, PyUntypedBuffer, ReadOnlyCell};
    use pyo3::exceptions::{PyBufferError, PyIndexError, PyOverflowError, PyValueError};
    use pyo3::ffi;
    use pyo3::prelude::*;
    use rust_scheduler::{Request, RequestQueue, simulate_fifo as simulate_rust_fifo};
    use std::cell::Cell;
    use std::ffi::c_int;
    use std::mem::MaybeUninit;

    // ---- Buffer helpers ----
    // A "buffer" is a Python object that exposes its raw memory, like a numpy uint64 array or array.array("Q").
    // These helpers give Rust a slice that points straight at that memory, so nothing is converted or copied.
    // The slices hold Cells (get/set) because Python owns the memory.
    // Requests are stored as rows of `width` numbers: 1-D (length divisible by width) or 2-D (width columns).

    // Get a buffer of u64 values from a Python object. An empty buffer gives None (zero rows): PyO3 refuses
    // some empty buffers, because an empty array.array has no data pointer to check.
    fn u64_buffer(obj: &Bound<'_, PyAny>) -> PyResult<Option<PyBuffer<u64>>> {
        let untyped = PyUntypedBuffer::get(obj)?;
        let holds_u64 = untyped.item_size() == 8 && <u64 as Element>::is_compatible_format(untyped.format());
        if untyped.len_bytes() == 0 && holds_u64 {
            return Ok(None);
        }
        untyped.into_typed().map(Some)
    }

    // Error unless the buffer is made of whole rows of `width` numbers
    fn check_rows(buffer: &PyBuffer<u64>, width: usize, name: &str) -> PyResult<()> {
        let whole_rows = match buffer.shape() {
            [len] => len % width == 0,
            [_, columns] => *columns == width,
            _ => false,
        };
        if !whole_rows {
            let message = format!("{name} must be 1-D with a length divisible by {width}, or 2-D with {width} columns");
            return Err(PyValueError::new_err(message));
        }
        Ok(())
    }

    // Read-only view of a buffer's rows
    fn rows<'a>(py: Python<'a>, buffer: &'a Option<PyBuffer<u64>>, width: usize, name: &str) -> PyResult<&'a [ReadOnlyCell<u64>]> {
        let Some(buffer) = buffer else { return Ok(&[]) };
        check_rows(buffer, width, name)?;
        buffer
            .as_slice(py)
            .ok_or_else(|| PyValueError::new_err(format!("{name} must be C-contiguous")))
    }

    // Writable view of a buffer's rows
    fn rows_mut<'a>(py: Python<'a>, buffer: &'a Option<PyBuffer<u64>>, width: usize, name: &str) -> PyResult<&'a [Cell<u64>]> {
        let Some(buffer) = buffer else { return Ok(&[]) };
        check_rows(buffer, width, name)?;
        if buffer.readonly() {
            return Err(PyValueError::new_err(format!("{name} must be writable")));
        }
        buffer
            .as_mut_slice(py)
            .ok_or_else(|| PyValueError::new_err(format!("{name} must be C-contiguous")))
    }

    // Error unless `index` is one of the buffer's rows
    fn check_index(index: usize, rows: usize, name: &str) -> PyResult<()> {
        if index < rows {
            return Ok(());
        }
        Err(PyIndexError::new_err(format!("row {index} is out of range: {name} has {rows} rows")))
    }

    // ---- Unsafe buffer helpers ----
    // u64_buffer goes through PyO3's PyBuffer, which asks Python for the full description (format, shape, strides)
    // and keeps the Py_buffer struct that Python fills in on the heap (a Box: one malloc and free per call). The
    // unsafe buffer methods instead keep that struct in a local variable and ask for only the address and length.
    // That makes each call cheaper, but the dtype is no longer checked: any contiguous, 8-byte-aligned buffer of
    // whole 24-byte rows is read as uint64 values. Rust still never reads or writes outside the buffer.

    // Get `obj`'s buffer into a local Py_buffer, run `use_buffer` on it, then release it. Python requires the
    // struct to stay at one address until it is released; it never leaves this function, so it never moves.
    fn with_stack_buffer<R>(
        obj: &Bound<'_, PyAny>,
        flags: c_int,
        use_buffer: impl FnOnce(&ffi::Py_buffer) -> PyResult<R>,
    ) -> PyResult<R> {
        // Releases the buffer on every way out of this function, including errors
        struct Release(*mut ffi::Py_buffer);
        impl Drop for Release {
            fn drop(&mut self) {
                // SAFETY: filled in by a successful PyObject_GetBuffer, still at the same address, released only
                // here, and the GIL is held for the whole call
                unsafe { ffi::PyBuffer_Release(self.0) }
            }
        }
        let mut storage = MaybeUninit::<ffi::Py_buffer>::uninit();
        let view = storage.as_mut_ptr();
        // SAFETY: obj is a live object and the GIL is held (we have a Bound); `view` is writable memory for the struct
        if unsafe { ffi::PyObject_GetBuffer(obj.as_ptr(), view, flags) } != 0 {
            return Err(PyErr::fetch(obj.py()));
        }
        let _release = Release(view);
        // SAFETY: PyObject_GetBuffer succeeded, so the struct is filled in
        use_buffer(unsafe { &*view })
    }

    // Error unless the memory starts on an 8-byte boundary, as u64 reads need
    fn check_aligned(view: &ffi::Py_buffer, name: &str) -> PyResult<()> {
        if (view.buf as usize) % align_of::<u64>() != 0 {
            return Err(PyBufferError::new_err(format!("{name} is not aligned for uint64")));
        }
        Ok(())
    }

    // The checked buffer as (address of the first u64, number of 3-value rows); the address is null when there
    // are no rows. Only the address and length were asked for (PyBUF_SIMPLE, or PyBUF_WRITABLE to write); Python's
    // rules make that memory contiguous (and writable when asked), so the checks left are the length and alignment.
    fn unsafe_rows(view: &ffi::Py_buffer, name: &str) -> PyResult<(*mut u64, usize)> {
        let len = view.len as usize;
        if len % 24 != 0 {
            return Err(PyValueError::new_err(format!("{name} must be whole rows of 3 uint64 values (24 bytes each)")));
        }
        if len == 0 {
            return Ok((std::ptr::null_mut(), 0));
        }
        check_aligned(view, name)?;
        Ok((view.buf.cast(), len / 24))
    }

    // Exposes a Rust struct as a python class
    #[pyclass]
    struct PyRequestQueue {
        //inner is common Rust naming for fields that store an object being wrapped
        inner: RequestQueue,
    }

    #[pymethods]
    impl PyRequestQueue {
        // new exposes this as a constructor for python to use when an instance is created
        #[new]
        fn new() -> Self {
            Self {
                inner: RequestQueue::new(),
            }
        }

        //Add a request to the back of Rust queue
        fn enqueue(&mut self, id: u64, arrival_ms: u64, duration_ms: u64) {
            self.inner.enqueue(Request {
                id,
                arrival_ms,
                duration_ms,
            });
        }

        fn dequeue(&mut self) -> Option<(u64, u64, u64)> {
            //Turn the popped request into a tuple for Python
            match self.inner.dequeue() {
                Some(popped_request) => Some((
                    popped_request.id,
                    popped_request.arrival_ms,
                    popped_request.duration_ms,
                )),
                None => None,
            }
        }

        //Append a batch after PyO3 converts and validates each tuple
        fn enqueue_batch(&mut self, requests: Vec<(u64, u64, u64)>) {
            for (id, arrival_ms, duration_ms) in requests {
                self.enqueue(id, arrival_ms, duration_ms);
            }
        }

        //Remove up to max_requests items, in FIFO order
        fn dequeue_batch(&mut self, max_requests: usize) -> Vec<(u64, u64, u64)> {
            //Let count be the requested amount or if queue contains less then take the len
            let count = max_requests.min(self.inner.len());
            let mut requests = Vec::with_capacity(count);
            for _ in 0..count {
                if let Some(request) = self.dequeue() {
                    requests.push(request)
                }
            }
            requests
        }

        // Append every (id, arrival_ms, duration_ms) row of a uint64 buffer, reading Python's memory directly.
        // The buffer is checked before the queue changes.
        fn enqueue_buffer(&mut self, py: Python<'_>, requests: &Bound<'_, PyAny>) -> PyResult<()> {
            let buffer = u64_buffer(requests)?;
            let cells = rows(py, &buffer, 3, "requests")?;
            for row in cells.chunks_exact(3) {
                self.inner.enqueue(Request {
                    id: row[0].get(),
                    arrival_ms: row[1].get(),
                    duration_ms: row[2].get(),
                });
            }
            Ok(())
        }

        // Remove requests in FIFO order into a writable uint64 buffer with 3 values per row, filling at most
        // all of its rows. Returns how many rows were written; rows after those are left unchanged.
        fn dequeue_into(&mut self, py: Python<'_>, out: &Bound<'_, PyAny>) -> PyResult<usize> {
            let buffer = u64_buffer(out)?;
            let cells = rows_mut(py, &buffer, 3, "out")?;
            let mut written = 0;
            for row in cells.chunks_exact(3) {
                match self.inner.dequeue() {
                    Some(request) => {
                        row[0].set(request.id);
                        row[1].set(request.arrival_ms);
                        row[2].set(request.duration_ms);
                        written += 1;
                    }
                    None => break,
                }
            }
            Ok(written)
        }

        // ---- Unsafe buffer: cheaper buffer calls (see "Unsafe buffer helpers") ----

        // enqueue_buffer without the dtype check and PyO3's heap allocation
        fn enqueue_buffer_unsafe(&mut self, requests: &Bound<'_, PyAny>) -> PyResult<()> {
            with_stack_buffer(requests, ffi::PyBUF_SIMPLE, |view| {
                let (values, rows) = unsafe_rows(view, "requests")?;
                // SAFETY: unsafe_rows checked that all `rows` rows are inside the buffer, which is held until we return
                unsafe { self.push_rows(values, 0, rows) };
                Ok(())
            })
        }

        // dequeue_into without the dtype check and PyO3's heap allocation; PyBUF_WRITABLE makes Python refuse
        // read-only buffers
        fn dequeue_into_unsafe(&mut self, out: &Bound<'_, PyAny>) -> PyResult<usize> {
            with_stack_buffer(out, ffi::PyBUF_WRITABLE, |view| {
                let (values, rows) = unsafe_rows(view, "out")?;
                // SAFETY: unsafe_rows checked the rows are inside the buffer; Python checked it is writable
                Ok(unsafe { self.pop_rows(values, 0, rows) })
            })
        }

        // One request: append row `index` of `requests`. Taking the whole array and a row number means Python
        // doesn't make a one-row view for every call.
        fn enqueue_row_unsafe(&mut self, requests: &Bound<'_, PyAny>, index: usize) -> PyResult<()> {
            with_stack_buffer(requests, ffi::PyBUF_SIMPLE, |view| {
                let (values, rows) = unsafe_rows(view, "requests")?;
                check_index(index, rows, "requests")?;
                // SAFETY: row `index` is inside the buffer
                unsafe { self.push_rows(values, index, 1) };
                Ok(())
            })
        }

        // One request: remove one into row `index` of `out`. False (row unchanged) if the queue is empty.
        fn dequeue_row_unsafe(&mut self, out: &Bound<'_, PyAny>, index: usize) -> PyResult<bool> {
            with_stack_buffer(out, ffi::PyBUF_WRITABLE, |view| {
                let (values, rows) = unsafe_rows(view, "out")?;
                check_index(index, rows, "out")?;
                // SAFETY: row `index` is inside the buffer, which Python checked is writable
                Ok(unsafe { self.pop_rows(values, index, 1) } == 1)
            })
        }

        // Support Python's len(queue) without changing the queue
        fn __len__(&self) -> usize {
            self.inner.len()
        }
    }

    // Plain Rust helpers for the unsafe buffer methods (not visible from Python). `values` is the address of 3-value rows.
    impl PyRequestQueue {
        // Append rows first..first + count.
        // SAFETY (caller): those rows are inside a readable buffer that stays held during the call.
        unsafe fn push_rows(&mut self, values: *const u64, first: usize, count: usize) {
            for row in first..first + count {
                // SAFETY: the caller guarantees the row is inside the buffer
                let request = unsafe {
                    let value = values.add(3 * row);
                    Request { id: value.read(), arrival_ms: value.add(1).read(), duration_ms: value.add(2).read() }
                };
                self.inner.enqueue(request);
            }
        }

        // Remove requests into rows first..first + count until the queue is empty; returns how many were written.
        // SAFETY (caller): those rows are inside a writable buffer that stays held during the call.
        unsafe fn pop_rows(&mut self, values: *mut u64, first: usize, count: usize) -> usize {
            for (written, row) in (first..first + count).enumerate() {
                let Some(request) = self.inner.dequeue() else { return written };
                // SAFETY: the caller guarantees the row is inside the buffer and writable
                unsafe {
                    let value = values.add(3 * row);
                    value.write(request.id);
                    value.add(1).write(request.arrival_ms);
                    value.add(2).write(request.duration_ms);
                }
            }
            count
        }
    }


    // Return request records in insertion order
    #[pyfunction]
    fn simulate_fifo(requests: Vec<(u64, u64, u64)>) -> PyResult<Vec<(u64, u64, u64, u64)>> {
        let mut queue = RequestQueue::new();
        //Finish time of the previous request
        let mut checked_now_ms: u64 = 0;
        //Check the time arithmetic
        for (id, arrival_ms, duration_ms) in requests {
            // Start time can only be when the previous request finishes
            let start_ms = checked_now_ms.max(arrival_ms);
            match start_ms.checked_add(duration_ms) {
                Some(finish_ms) => checked_now_ms = finish_ms,
                None => return Err(PyOverflowError::new_err("finish_ms exceeds u64"))
            }
            queue.enqueue(Request {id, arrival_ms, duration_ms});
        }
        let records = simulate_rust_fifo(&mut queue);
        let mut results = Vec::with_capacity(records.len());
        for record in records {
            results.push((record.id, record.start_ms, record.finish_ms, record.wait_ms));

        }
        // Finally the function succeeds and return the results
        Ok(results)
    }

    // Same simulation as simulate_fifo, but through buffers instead of lists of tuples: reads (id, arrival_ms,
    // duration_ms) rows from `requests` and writes (id, start_ms, finish_ms, wait_ms) rows into `out`, a
    // writable uint64 buffer with at least one 4-value row per request. Returns the number of records. Like
    // simulate_fifo it checks for overflow before running the unchanged rust_scheduler simulation, so `out`
    // is untouched when it raises.
    #[pyfunction]
    fn simulate_fifo_into(py: Python<'_>, requests: &Bound<'_, PyAny>, out: &Bound<'_, PyAny>) -> PyResult<usize> {
        let input = u64_buffer(requests)?;
        let output = u64_buffer(out)?;
        let input_cells = rows(py, &input, 3, "requests")?;
        let output_cells = rows_mut(py, &output, 4, "out")?;
        let count = input_cells.len() / 3;
        if output_cells.len() / 4 < count {
            return Err(PyValueError::new_err(format!("out has room for {} records, need {count}", output_cells.len() / 4)));
        }
        let mut queue = RequestQueue::new();
        let mut checked_now_ms: u64 = 0;
        for row in input_cells.chunks_exact(3) {
            let (id, arrival_ms, duration_ms) = (row[0].get(), row[1].get(), row[2].get());
            let start_ms = checked_now_ms.max(arrival_ms);
            match start_ms.checked_add(duration_ms) {
                Some(finish_ms) => checked_now_ms = finish_ms,
                None => return Err(PyOverflowError::new_err("finish_ms exceeds u64")),
            }
            queue.enqueue(Request { id, arrival_ms, duration_ms });
        }
        for (record, row) in simulate_rust_fifo(&mut queue).into_iter().zip(output_cells.chunks_exact(4)) {
            row[0].set(record.id);
            row[1].set(record.start_ms);
            row[2].set(record.finish_ms);
            row[3].set(record.wait_ms);
        }
        Ok(count)
    }
    // Expose this function directly on the Python module
    #[pyfunction]
    fn count_requests(ids: Vec<u64>) -> usize {
        ids.len()
    }

    // Basic function to measure the cost of a Python to Rust call
    #[pyfunction]
    fn ping() -> u64 {
        1
    }
}
