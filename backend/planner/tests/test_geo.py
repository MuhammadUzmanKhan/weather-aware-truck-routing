import numpy as np
from django.test import SimpleTestCase

from planner.services import geo


class GeoTests(SimpleTestCase):
    def test_decode_polyline_reference_example(self):
        # Example from Google's polyline algorithm documentation (precision 5).
        coords = geo.decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@", precision=5)
        np.testing.assert_allclose(coords, [[38.5, -120.2], [40.7, -120.95], [43.252, -126.453]])

    def test_haversine_one_degree_latitude(self):
        self.assertAlmostEqual(float(geo.haversine_m(0, 0, 1, 0)) / 1000, 111.19, places=1)

    def test_interpolate_along(self):
        line = np.array([[0.0, 0.0], [0.0, 1.0], [0.0, 2.0]])
        cum = geo.cumulative_distance_m(line)
        mid = geo.interpolate_along(line, cum, [cum[-1] / 2])[0]
        np.testing.assert_allclose(mid, [0.0, 1.0], atol=1e-9)

    def test_simplify_keeps_corners_and_drops_collinear_points(self):
        line = np.array([[0, 0], [0, 1], [0, 2], [1, 2], [2, 2]], dtype=float)
        self.assertEqual(geo.simplify_indices(line, 0.01).tolist(), [0, 2, 4])

    def test_min_distance_to_polyline(self):
        line = np.column_stack([np.zeros(101), np.linspace(0, 1, 101)])
        d = geo.min_distance_to_polyline_m(np.array([[0.1, 0.5]]), line)[0]
        self.assertAlmostEqual(d / 1000, 11.1, delta=0.2)
