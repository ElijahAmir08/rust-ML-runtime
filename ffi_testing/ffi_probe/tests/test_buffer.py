"""Tests for the buffer (zero-copy) interface: simulate_fifo_into, PyRequestQueue.enqueue_buffer/dequeue_into.

The core tests use array.array("Q") (standard library, unsigned 64-bit) so they run without numpy; the numpy
tests are skipped when numpy isn't installed.
"""
import random
import unittest
from array import array
from collections import deque

from ffi_probe import PyRequestQueue, simulate_fifo, simulate_fifo_into

try:
    import numpy as np
except ImportError:
    np = None

U64_MAX = 2**64 - 1


def flat(rows):
    return array("Q", [value for row in rows for value in row])


def unflatten(values, width):
    return [tuple(values[i:i + width]) for i in range(0, len(values), width)]


def seeded_requests(rng, count):
    return [(index % 13, rng.randrange(1000), rng.randrange(100)) for index in range(count)]


class SimulateIntoTests(unittest.TestCase):
    def test_matches_tuple_interface_on_seeded_inputs(self):
        rng = random.Random(263)
        for count in (0, 1, 2, 17, 100, 1000):
            with self.subTest(count=count):
                requests = seeded_requests(rng, count)
                out = array("Q", [0] * (4 * count))
                self.assertEqual(simulate_fifo_into(flat(requests), out), count)
                self.assertEqual(unflatten(out, 4), simulate_fifo(requests))

    def test_waiting_idle_time_and_zero_duration(self):
        out = array("Q", [0] * 12)
        simulate_fifo_into(flat([(1, 5, 10), (2, 8, 3), (3, 30, 0)]), out)
        self.assertEqual(unflatten(out, 4), [(1, 5, 15, 0), (2, 15, 18, 7), (3, 30, 30, 0)])

    def test_input_unchanged_and_extra_output_rows_untouched(self):
        requests = flat([(1, 5, 10)])
        original = requests.tolist()
        out = array("Q", [7] * 8)
        self.assertEqual(simulate_fifo_into(requests, out), 1)
        self.assertEqual(requests.tolist(), original)
        self.assertEqual(out.tolist(), [1, 5, 15, 0, 7, 7, 7, 7])

    def test_empty_buffers(self):
        self.assertEqual(simulate_fifo_into(array("Q"), array("Q")), 0)
        self.assertEqual(simulate_fifo_into(array("Q"), array("Q", [5] * 4)), 0)
        with self.assertRaises(BufferError):
            simulate_fifo_into(array("d"), array("Q"))
        queue = PyRequestQueue()
        queue.enqueue_buffer(array("Q"))
        queue.enqueue(1, 2, 3)
        self.assertEqual(queue.dequeue_into(array("Q")), 0)
        self.assertEqual(len(queue), 1)

    def test_largest_valid_u64_values(self):
        out = array("Q", [0] * 4)
        simulate_fifo_into(flat([(U64_MAX, U64_MAX, 0)]), out)
        self.assertEqual(out.tolist(), [U64_MAX, U64_MAX, U64_MAX, 0])

    def test_overflow_raises_and_leaves_output_untouched(self):
        for requests in ([(1, U64_MAX, 1)], [(1, 0, U64_MAX), (2, 0, 1)]):
            with self.subTest(requests=requests):
                out = array("Q", [9] * (4 * len(requests)))
                with self.assertRaisesRegex(OverflowError, "finish_ms exceeds u64"):
                    simulate_fifo_into(flat(requests), out)
                self.assertEqual(set(out), {9})

    def test_invalid_buffers(self):
        out = array("Q", [0] * 8)
        cases = [
            ([(1, 2, 3)], TypeError),                 # a list has no buffer
            (array("q", [1, 2, 3]), BufferError),     # signed
            (array("d", [1, 2, 3]), BufferError),     # float
            (array("Q", [1, 2, 3, 4]), ValueError),   # not whole rows
        ]
        for requests, error in cases:
            with self.subTest(requests=requests):
                with self.assertRaises(error):
                    simulate_fifo_into(requests, out)

    def test_output_too_small_or_read_only(self):
        requests = flat([(1, 0, 1), (2, 0, 1)])
        with self.assertRaisesRegex(ValueError, "room for 1 records, need 2"):
            simulate_fifo_into(requests, array("Q", [0] * 4))
        with self.assertRaisesRegex(ValueError, "4 columns|divisible by 4"):
            simulate_fifo_into(requests, array("Q", [0] * 9))
        with self.assertRaisesRegex(ValueError, "writable"):
            simulate_fifo_into(requests, memoryview(array("Q", [0] * 8)).toreadonly())


class QueueBufferTests(unittest.TestCase):
    def test_enqueue_buffer_then_dequeue_into(self):
        queue = PyRequestQueue()
        queue.enqueue_buffer(flat([(1, 2, 3), (4, 5, 6)]))
        self.assertEqual(len(queue), 2)
        out = array("Q", [0] * 9)
        self.assertEqual(queue.dequeue_into(out), 2)
        self.assertEqual(out.tolist(), [1, 2, 3, 4, 5, 6, 0, 0, 0])
        self.assertEqual(len(queue), 0)
        self.assertEqual(queue.dequeue_into(out), 0)

    def test_dequeue_into_fills_at_most_its_rows(self):
        queue = PyRequestQueue()
        queue.enqueue_buffer(flat([(i, i, i) for i in range(5)]))
        out = array("Q", [0] * 6)
        self.assertEqual(queue.dequeue_into(out), 2)
        self.assertEqual(unflatten(out, 3), [(0, 0, 0), (1, 1, 1)])
        self.assertEqual(len(queue), 3)

    def test_u64_boundaries(self):
        queue = PyRequestQueue()
        queue.enqueue_buffer(flat([(U64_MAX, 0, U64_MAX)]))
        self.assertEqual(queue.dequeue(), (U64_MAX, 0, U64_MAX))

    def test_invalid_buffers_leave_queue_unchanged(self):
        queue = PyRequestQueue()
        queue.enqueue(7, 8, 9)
        for requests, error in [([(1, 2, 3)], TypeError), (array("d", [1, 2, 3]), BufferError),
                                (array("Q", [1, 2]), ValueError), (None, TypeError)]:
            with self.subTest(requests=requests):
                with self.assertRaises(error):
                    queue.enqueue_buffer(requests)
                self.assertEqual(len(queue), 1)
        for out, error in [(memoryview(array("Q", [0] * 3)).toreadonly(), ValueError), (array("Q", [0] * 4), ValueError), (array("d", [0] * 3), BufferError)]:
            with self.subTest(out=out):
                with self.assertRaises(error):
                    queue.dequeue_into(out)
                self.assertEqual(len(queue), 1)
        self.assertEqual(queue.dequeue(), (7, 8, 9))

    def test_mixed_with_tuple_interface_against_deque(self):
        queue = PyRequestQueue()
        expected = deque()
        rng = random.Random(265)
        for step in range(1000):
            action = rng.randrange(4)
            if action == 0:
                requests = [(step, offset, rng.randrange(20)) for offset in range(rng.randrange(12))]
                queue.enqueue_buffer(flat(requests))
                expected.extend(requests)
            elif action == 1:
                request = (step, rng.randrange(100), 0)
                queue.enqueue(*request)
                expected.append(request)
            elif action == 2:
                out = array("Q", [0] * (3 * rng.randrange(16)))
                written = queue.dequeue_into(out)
                reference = [expected.popleft() for _ in range(min(len(out) // 3, len(expected)))]
                self.assertEqual(written, len(reference))
                self.assertEqual(unflatten(out, 3)[:written], reference)
            else:
                count = rng.randrange(8)
                reference = [expected.popleft() for _ in range(min(count, len(expected)))]
                self.assertEqual(queue.dequeue_batch(count), reference)
            self.assertEqual(len(queue), len(expected))


def resizable(values):
    """A bytearray holding uint64 values. Python refuses to resize a bytearray while a buffer of it is held,
    so resizing it after a call proves the call released its buffer."""
    return bytearray(array("Q", values).tobytes())


def assert_released(test, data):
    data.extend(bytes(24))  # BufferError if a buffer is still held
    del data[-24:]


class UnsafeBufferTests(unittest.TestCase):
    """enqueue_buffer_unsafe / dequeue_into_unsafe / enqueue_row_unsafe / dequeue_row_unsafe."""

    def test_batch_round_trip(self):
        queue = PyRequestQueue()
        queue.enqueue_buffer_unsafe(flat([(1, 2, 3), (4, 5, 6)]))
        self.assertEqual(len(queue), 2)
        out = array("Q", [0] * 9)
        self.assertEqual(queue.dequeue_into_unsafe(out), 2)
        self.assertEqual(out.tolist(), [1, 2, 3, 4, 5, 6, 0, 0, 0])  # extra row untouched
        self.assertEqual(len(queue), 0)
        self.assertEqual(queue.dequeue_into_unsafe(out), 0)

    def test_dequeue_into_fills_at_most_its_rows(self):
        queue = PyRequestQueue()
        queue.enqueue_buffer_unsafe(flat([(i, i, i) for i in range(5)]))
        out = array("Q", [0] * 6)
        self.assertEqual(queue.dequeue_into_unsafe(out), 2)
        self.assertEqual(unflatten(out, 3), [(0, 0, 0), (1, 1, 1)])
        self.assertEqual(queue.dequeue_batch(10), [(2, 2, 2), (3, 3, 3), (4, 4, 4)])

    def test_empty_buffers(self):
        queue = PyRequestQueue()
        queue.enqueue_buffer_unsafe(array("Q"))
        queue.enqueue_buffer_unsafe(b"")
        self.assertEqual(len(queue), 0)
        queue.enqueue(1, 2, 3)
        self.assertEqual(queue.dequeue_into_unsafe(array("Q")), 0)
        self.assertEqual(queue.dequeue_into_unsafe(bytearray()), 0)
        self.assertEqual(len(queue), 1)

    def test_rows_by_index(self):
        requests = flat([(10, 11, 12), (20, 21, 22), (30, 31, 32)])
        queue = PyRequestQueue()
        for index in (2, 0, 1):
            queue.enqueue_row_unsafe(requests, index)
        self.assertEqual(requests.tolist(), [10, 11, 12, 20, 21, 22, 30, 31, 32])  # input unchanged
        out = array("Q", [7] * 9)
        for index in (1, 2, 0):
            self.assertTrue(queue.dequeue_row_unsafe(out, index))
        self.assertEqual(unflatten(out, 3), [(20, 21, 22), (30, 31, 32), (10, 11, 12)])
        self.assertEqual(len(queue), 0)

    def test_dequeue_row_from_empty_queue_leaves_row_unchanged(self):
        out = array("Q", [7] * 6)
        self.assertFalse(PyRequestQueue().dequeue_row_unsafe(out, 1))
        self.assertEqual(set(out), {7})

    def test_u64_boundaries(self):
        queue = PyRequestQueue()
        queue.enqueue_buffer_unsafe(flat([(U64_MAX, 0, U64_MAX)]))
        queue.enqueue_row_unsafe(flat([(0, U64_MAX, 0)]), 0)
        out = array("Q", [1] * 6)
        self.assertEqual(queue.dequeue_into_unsafe(out), 2)
        self.assertEqual(unflatten(out, 3), [(U64_MAX, 0, U64_MAX), (0, U64_MAX, 0)])

    def test_dtype_is_not_checked(self):
        # By design: any 24-byte rows are read as raw uint64 bits (the checked methods raise BufferError here)
        queue = PyRequestQueue()
        queue.enqueue_buffer_unsafe(array("q", [-1, 2, 3]))
        queue.enqueue_buffer_unsafe(array("d", [1.0, 0.0, 0.0]))
        self.assertEqual(queue.dequeue_batch(2), [(U64_MAX, 2, 3), (0x3FF0000000000000, 0, 0)])

    def test_out_of_range_index_raises_and_leaves_everything_unchanged(self):
        queue = PyRequestQueue()
        queue.enqueue(7, 8, 9)
        requests = flat([(1, 2, 3), (4, 5, 6)])
        out = array("Q", [5] * 6)
        for index in (2, 1000, 2**63):
            with self.subTest(index=index):
                with self.assertRaisesRegex(IndexError, "out of range"):
                    queue.enqueue_row_unsafe(requests, index)
                with self.assertRaisesRegex(IndexError, "out of range"):
                    queue.dequeue_row_unsafe(out, index)
                self.assertEqual(len(queue), 1)
                self.assertEqual(set(out), {5})
        with self.assertRaises(OverflowError):  # negative indexes are refused by the usize conversion
            queue.enqueue_row_unsafe(requests, -1)
        with self.assertRaises(IndexError):  # no rows at all
            queue.dequeue_row_unsafe(array("Q"), 0)
        self.assertEqual(queue.dequeue(), (7, 8, 9))

    def test_invalid_buffers_leave_queue_unchanged(self):
        unaligned = memoryview(bytearray(25))[1:]  # 24 bytes starting 1 byte past an aligned address
        strided = memoryview(array("Q", [0] * 6))[::2]
        read_only = memoryview(array("Q", [0] * 3)).toreadonly()
        queue = PyRequestQueue()
        queue.enqueue(7, 8, 9)
        for requests, error in [([(1, 2, 3)], TypeError), (None, TypeError), (array("Q", [1, 2]), ValueError),
                                (bytes(25), ValueError), (unaligned, BufferError), (strided, BufferError)]:
            with self.subTest(requests=requests):
                with self.assertRaises(error):
                    queue.enqueue_buffer_unsafe(requests)
                with self.assertRaises(error):
                    queue.enqueue_row_unsafe(requests, 0)
                self.assertEqual(len(queue), 1)
        for out, error in [(read_only, BufferError), (bytes(24), BufferError), (array("Q", [0] * 4), ValueError),
                           (unaligned, BufferError), (strided, BufferError), ([0, 0, 0], TypeError)]:
            with self.subTest(out=out):
                with self.assertRaises(error):
                    queue.dequeue_into_unsafe(out)
                with self.assertRaises(error):
                    queue.dequeue_row_unsafe(out, 0)
                self.assertEqual(len(queue), 1)
        self.assertEqual(queue.dequeue(), (7, 8, 9))

    def test_buffers_are_released_after_success_and_errors(self):
        queue = PyRequestQueue()
        data = resizable([1, 2, 3, 4, 5, 6])
        queue.enqueue_buffer_unsafe(data)
        assert_released(self, data)
        queue.enqueue_row_unsafe(data, 1)
        assert_released(self, data)
        out = resizable([0] * 6)
        self.assertEqual(queue.dequeue_into_unsafe(out), 2)
        assert_released(self, out)
        self.assertTrue(queue.dequeue_row_unsafe(out, 0))
        assert_released(self, out)
        self.assertEqual(array("Q", bytes(out)).tolist(), [4, 5, 6, 4, 5, 6])
        for call in (lambda: queue.enqueue_row_unsafe(data, 99), lambda: queue.dequeue_row_unsafe(out, 99)):
            with self.assertRaises(IndexError):
                call()
        assert_released(self, data)
        assert_released(self, out)
        bad = bytearray(25)  # not whole rows
        with self.assertRaises(ValueError):
            queue.enqueue_buffer_unsafe(bad)
        with self.assertRaises(ValueError):
            queue.dequeue_into_unsafe(bad)
        assert_released(self, bad)

    def test_mixed_with_every_interface_against_deque(self):
        queue = PyRequestQueue()
        expected = deque()
        rng = random.Random(267)
        for step in range(2000):
            action = rng.randrange(6)
            if action == 0:
                requests = [(step, offset, rng.randrange(U64_MAX)) for offset in range(rng.randrange(12))]
                queue.enqueue_buffer_unsafe(flat(requests))
                expected.extend(requests)
            elif action == 1:
                requests = [(step, offset, rng.randrange(20)) for offset in range(1 + rng.randrange(4))]
                index = rng.randrange(len(requests))
                queue.enqueue_row_unsafe(flat(requests), index)
                expected.append(requests[index])
            elif action == 2:
                request = (step, rng.randrange(100), 0)
                queue.enqueue(*request)
                expected.append(request)
            elif action == 3:
                out = array("Q", [0] * (3 * rng.randrange(16)))
                written = queue.dequeue_into_unsafe(out)
                reference = [expected.popleft() for _ in range(min(len(out) // 3, len(expected)))]
                self.assertEqual(written, len(reference))
                self.assertEqual(unflatten(out, 3)[:written], reference)
            elif action == 4:
                out = array("Q", [U64_MAX] * 12)
                index = rng.randrange(4)
                got = queue.dequeue_row_unsafe(out, index)
                self.assertEqual(got, bool(expected))
                if got:
                    self.assertEqual(unflatten(out, 3)[index], expected.popleft())
                self.assertEqual(set(out[:3 * index] + out[3 * index + 3:]), {U64_MAX})
            else:
                count = rng.randrange(8)
                reference = [expected.popleft() for _ in range(min(count, len(expected)))]
                self.assertEqual(queue.dequeue_batch(count), reference)
            self.assertEqual(len(queue), len(expected))


@unittest.skipIf(np is None, "numpy not installed")
class NumpyUnsafeTests(unittest.TestCase):
    def test_two_dimensional_arrays_and_views(self):
        queue = PyRequestQueue()
        requests = np.arange(12, dtype=np.uint64).reshape(4, 3)
        queue.enqueue_buffer_unsafe(requests[:2])
        for index in (2, 3):
            queue.enqueue_row_unsafe(requests, index)
        out = np.zeros((4, 3), dtype=np.uint64)
        self.assertEqual(queue.dequeue_into_unsafe(out[:3]), 3)
        self.assertTrue(queue.dequeue_row_unsafe(out, 3))
        self.assertEqual(out.tolist(), requests.tolist())

    def test_non_contiguous_and_read_only_are_refused(self):
        queue = PyRequestQueue()
        queue.enqueue(1, 2, 3)
        array_2d = np.zeros((4, 3), dtype=np.uint64)
        for bad in (array_2d[::2], np.zeros((3, 4), dtype=np.uint64).T):
            with self.subTest(shape=bad.shape):
                with self.assertRaises((BufferError, ValueError)):
                    queue.enqueue_buffer_unsafe(bad)
                with self.assertRaises((BufferError, ValueError)):
                    queue.dequeue_into_unsafe(bad)
        array_2d.setflags(write=False)
        with self.assertRaises((BufferError, ValueError)):
            queue.dequeue_into_unsafe(array_2d)
        self.assertEqual(len(queue), 1)


@unittest.skipIf(np is None, "numpy not installed")
class NumpyTests(unittest.TestCase):
    def test_two_dimensional_arrays(self):
        requests = np.array([(1, 5, 10), (2, 8, 3)], dtype=np.uint64)
        out = np.zeros((2, 4), dtype=np.uint64)
        self.assertEqual(simulate_fifo_into(requests, out), 2)
        self.assertEqual(out.tolist(), [[1, 5, 15, 0], [2, 15, 18, 7]])

    def test_views_write_into_the_parent_array(self):
        queue = PyRequestQueue()
        queue.enqueue_buffer(np.arange(12, dtype=np.uint64).reshape(4, 3))
        out = np.zeros((4, 3), dtype=np.uint64)
        self.assertEqual(queue.dequeue_into(out[:2]), 2)
        self.assertEqual(queue.dequeue_into(out[2:]), 2)
        self.assertEqual(out.tolist(), np.arange(12).reshape(4, 3).tolist())

    def test_non_contiguous_wrong_dtype_and_read_only(self):
        requests = np.zeros((4, 3), dtype=np.uint64)
        out = np.zeros((4, 4), dtype=np.uint64)
        with self.assertRaisesRegex(ValueError, "C-contiguous"):
            simulate_fifo_into(requests[::2], out)
        with self.assertRaisesRegex(ValueError, "C-contiguous"):
            simulate_fifo_into(np.zeros((3, 4), dtype=np.uint64).T, out)
        with self.assertRaisesRegex(ValueError, "3 columns"):
            simulate_fifo_into(np.zeros((2, 2), dtype=np.uint64), out)
        with self.assertRaises(BufferError):
            simulate_fifo_into(requests.astype(np.int64), out)
        out.setflags(write=False)
        with self.assertRaisesRegex(ValueError, "writable"):
            simulate_fifo_into(requests, out)


if __name__ == "__main__":
    unittest.main()
