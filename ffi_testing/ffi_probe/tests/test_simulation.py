import random
import unittest

from ffi_probe import simulate_fifo

class SimulationTests(unittest.TestCase):
    def test_empty_input(self):
        self.assertEqual(simulate_fifo([]), [])

    def test_waiting_idle_time_and_zero_duration(self):
        requests = [(1, 5, 10), (2, 8, 3), (3, 30, 0)]
        expected = [(1, 5, 15, 0), (2, 15, 18, 7), (3, 30, 30, 0)]
        self.assertEqual(simulate_fifo(requests), expected)

    def test_insertion_order_and_duplicate_ids(self):
        requests = [(9, 100, 0), (2, 0, 25), (9, 5, 5)]
        self.assertEqual(simulate_fifo(requests),
                         [(9, 100, 100, 0), (2, 100, 125, 100), (9, 125, 130, 120)])

    def test_seeded_inputs_against_python_reference(self):
        rng = random.Random(263)
        for count in (1, 2, 17, 100, 1000):
            requests = [(index % 13, rng.randrange(1000), rng.randrange(100)) for index in range(count)]
            expected = []
            now_ms = 0
            for id, arrival_ms, duration_ms in requests:
                start_ms = max(now_ms, arrival_ms)
                finish_ms = start_ms + duration_ms
                expected.append((id, start_ms, finish_ms, start_ms - arrival_ms))
                now_ms = finish_ms
            self.assertEqual(simulate_fifo(requests), expected)

    def test_input_is_unchanged_and_calls_have_independent_clocks(self):
        requests = [(1, 5, 10)]
        original = requests.copy()
        self.assertEqual(simulate_fifo(requests), [(1, 5, 15, 0)])
        self.assertEqual(requests, original)
        self.assertEqual(simulate_fifo(requests), [(1, 5, 15, 0)])
        self.assertEqual(simulate_fifo([(2, 0, 1)]), [(2, 0, 1, 0)])

    def test_largest_valid_u64_values(self):
        largest = 2**64 - 1
        self.assertEqual(simulate_fifo([(largest, largest, 0)]), [(largest, largest, largest, 0)])
        self.assertEqual(simulate_fifo([(1, 0, largest)]), [(1, 0, largest, 0)])

    def test_overflow_is_a_python_exception(self):
        largest = 2**64 - 1
        for requests in ([(1, largest, 1)], [(1, 0, largest), (2, 0, 1)]):
            with self.subTest(requests=requests):
                with self.assertRaisesRegex(OverflowError, "finish_ms exceeds u64"):
                    simulate_fifo(requests)
        self.assertEqual(simulate_fifo([(1, 0, 1)]), [(1, 0, 1, 0)])

    def test_invalid_numeric_values(self):
        for field in range(3):
            for value, error in [(-1, OverflowError), (2**64, OverflowError), (1.5, TypeError), (None, TypeError)]:
                with self.subTest(field=field, value=value):
                    request = [1, 2, 3]
                    request[field] = value
                    with self.assertRaises(error):
                        simulate_fifo([tuple(request)])

    def test_invalid_tuple_shape(self):
        with self.assertRaises(ValueError):
            simulate_fifo([(1, 2)])


if __name__ == "__main__":
    unittest.main()