#!/usr/bin/env python3
"""
Unit and integration tests for METAR MCP server
"""

import json
import sqlite3
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock, patch

import httpx

# Import components to test
from server import (
    MetarCache, MetarParser, HumanReadableFormatter, TAFParser,
    fetch_metar, fetch_taf
)


class TestMetarParser(unittest.TestCase):
    """Unit tests for METAR parsing."""

    def setUp(self):
        self.parser = MetarParser()

    def test_parse_complete_metar(self):
        """Test parsing a complete METAR string."""
        metar = "EFHK 021720Z 18012KT 9999 FEW020 BKN050 12/08 Q1013"
        result = self.parser.parse(metar)

        self.assertEqual(result["station"], "EFHK")
        self.assertEqual(result["time"], "021720Z")
        self.assertEqual(result["wind"]["direction"], 180)
        self.assertEqual(result["wind"]["speed_kt"], 12)
        self.assertEqual(result["visibility"], "9999")
        self.assertEqual(result["temperature"], 12)
        self.assertEqual(result["dewpoint"], 8)
        self.assertEqual(result["pressure_hPa"], 1013)
        self.assertIn("FEW020", result["clouds"])
        self.assertIn("BKN050", result["clouds"])

    def test_parse_with_gusts(self):
        """Test parsing METAR with wind gusts."""
        metar = "KJFK 021751Z 27018G25KT 10SM FEW250 22/14 A3012"
        result = self.parser.parse(metar)

        self.assertEqual(result["station"], "KJFK")
        self.assertEqual(result["wind"]["direction"], 270)
        self.assertEqual(result["wind"]["speed_kt"], 18)
        self.assertEqual(result["wind"]["gust_kt"], 25)

    def test_parse_variable_wind(self):
        """Test parsing METAR with variable wind."""
        metar = "EGLL 021750Z VRB03KT 9999 SCT040 15/10 Q1015"
        result = self.parser.parse(metar)

        self.assertEqual(result["station"], "EGLL")
        self.assertEqual(result["wind"]["direction"], "VRB")
        self.assertEqual(result["wind"]["speed_kt"], 3)

    def test_parse_negative_temperature(self):
        """Test parsing METAR with negative temperatures."""
        metar = "EFRO 021750Z 09005KT 9999 BKN012 M02/M04 Q1008"
        result = self.parser.parse(metar)

        self.assertEqual(result["station"], "EFRO")
        self.assertEqual(result["temperature"], -2)
        self.assertEqual(result["dewpoint"], -4)

    def test_parse_altimeter_setting(self):
        """Test parsing METAR with altimeter setting (A) instead of QNH (Q)."""
        metar = "KORD 021856Z 27015KT 10SM FEW055 BKN250 18/09 A2990"
        result = self.parser.parse(metar)

        self.assertEqual(result["station"], "KORD")
        # A2990 = 29.90 inHg ≈ 1012 hPa
        self.assertIsNotNone(result["pressure_hPa"])
        self.assertAlmostEqual(result["pressure_hPa"], 1012, delta=2)

    def test_parse_minimal_metar(self):
        """Test parsing a minimal METAR string."""
        metar = "EFHK 021720Z"
        result = self.parser.parse(metar)

        self.assertEqual(result["station"], "EFHK")
        self.assertEqual(result["time"], "021720Z")
        self.assertIsNone(result["temperature"])
        self.assertIsNone(result["pressure_hPa"])

    def test_parse_empty_metar(self):
        """Test parsing an empty METAR string."""
        metar = ""
        result = self.parser.parse(metar)

        self.assertIsNone(result["station"])
        self.assertEqual(result["raw"], "")

    def test_parse_multiple_cloud_layers(self):
        """Test parsing METAR with multiple cloud layers."""
        metar = "EFHK 021720Z 18012KT 9999 FEW010 SCT025 BKN040 OVC100 12/08 Q1013"
        result = self.parser.parse(metar)

        self.assertEqual(len(result["clouds"]), 4)
        self.assertIn("FEW010", result["clouds"])
        self.assertIn("SCT025", result["clouds"])
        self.assertIn("BKN040", result["clouds"])
        self.assertIn("OVC100", result["clouds"])


class TestMetarCache(unittest.TestCase):
    """Unit tests for METAR caching."""

    def setUp(self):
        self.test_db_path = Path("/tmp/test_metar_cache.db")
        if self.test_db_path.exists():
            self.test_db_path.unlink()
        self.cache = MetarCache(self.test_db_path)

    def tearDown(self):
        if self.test_db_path.exists():
            self.test_db_path.unlink()

    def test_cache_set_and_get(self):
        """Test setting and getting cache data."""
        icao_code = "EFHK"
        raw_metar = "EFHK 021720Z 18012KT 9999 FEW020 12/08 Q1013"
        parsed_data = {"station": "EFHK", "temperature": 12}

        self.cache.set(icao_code, raw_metar, parsed_data)
        result = self.cache.get(icao_code)

        self.assertIsNotNone(result)
        self.assertEqual(result["raw_metar"], raw_metar)
        self.assertEqual(result["parsed_data"]["station"], "EFHK")
        self.assertEqual(result["parsed_data"]["temperature"], 12)

    def test_cache_get_nonexistent(self):
        """Test getting data that doesn't exist in cache."""
        result = self.cache.get("XXXX")
        self.assertIsNone(result)

    def test_cache_expiration(self):
        """Test that cache expires after TTL."""
        icao_code = "EFHK"
        raw_metar = "EFHK 021720Z 18012KT 9999 FEW020 12/08 Q1013"
        parsed_data = {"station": "EFHK"}

        # Set cache entry
        self.cache.set(icao_code, raw_metar, parsed_data)

        # Manually update timestamp to be 31 minutes ago
        conn = sqlite3.connect(self.test_db_path)
        cursor = conn.cursor()
        old_time = (datetime.now() - timedelta(minutes=31)).isoformat()
        cursor.execute(
            "UPDATE metar_cache SET cached_at = ? WHERE icao_code = ?",
            (old_time, icao_code)
        )
        conn.commit()
        conn.close()

        # Should return None as cache is expired
        result = self.cache.get(icao_code)
        self.assertIsNone(result)

    def test_cache_case_insensitive(self):
        """Test that cache is case-insensitive for ICAO codes."""
        raw_metar = "EFHK 021720Z 18012KT 9999 FEW020 12/08 Q1013"
        parsed_data = {"station": "EFHK"}

        self.cache.set("efhk", raw_metar, parsed_data)
        result = self.cache.get("EFHK")

        self.assertIsNotNone(result)
        self.assertEqual(result["raw_metar"], raw_metar)

    def test_cache_replace_existing(self):
        """Test that setting cache replaces existing entry."""
        icao_code = "EFHK"
        raw_metar_1 = "EFHK 021720Z 18012KT 9999 FEW020 12/08 Q1013"
        parsed_data_1 = {"temperature": 12}

        raw_metar_2 = "EFHK 021820Z 19015KT 9999 SCT030 14/09 Q1015"
        parsed_data_2 = {"temperature": 14}

        self.cache.set(icao_code, raw_metar_1, parsed_data_1)
        self.cache.set(icao_code, raw_metar_2, parsed_data_2)

        result = self.cache.get(icao_code)
        self.assertEqual(result["raw_metar"], raw_metar_2)
        self.assertEqual(result["parsed_data"]["temperature"], 14)


class TestMetarFetch(unittest.IsolatedAsyncioTestCase):
    """Integration tests for METAR fetching."""

    @patch('httpx.AsyncClient.get')
    async def test_fetch_metar_success(self, mock_get):
        """Test successful METAR fetch."""
        mock_response = MagicMock()
        mock_response.text = "EFHK 021720Z 18012KT 9999 FEW020 12/08 Q1013"
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response

        result = await fetch_metar("EFHK")
        self.assertEqual(result, "EFHK 021720Z 18012KT 9999 FEW020 12/08 Q1013")

    @patch('httpx.AsyncClient.get')
    async def test_fetch_metar_not_found(self, mock_get):
        """Test METAR fetch with no data."""
        mock_response = MagicMock()
        mock_response.text = ""
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response

        with self.assertRaises(ValueError):
            await fetch_metar("XXXX")

    @patch('httpx.AsyncClient.get')
    async def test_fetch_metar_http_error(self, mock_get):
        """Test METAR fetch with HTTP error."""
        mock_get.side_effect = httpx.HTTPError("Connection error")

        with self.assertRaises(httpx.HTTPError):
            await fetch_metar("EFHK")

    @patch('httpx.AsyncClient.get')
    async def test_fetch_metar_case_handling(self, mock_get):
        """Test that fetch handles lowercase ICAO codes."""
        mock_response = MagicMock()
        mock_response.text = "EFHK 021720Z 18012KT 9999 FEW020 12/08 Q1013"
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response

        result = await fetch_metar("efhk")
        self.assertIn("EFHK", result)


class TestIntegration(unittest.IsolatedAsyncioTestCase):
    """Integration tests for the full workflow."""

    def setUp(self):
        self.test_db_path = Path("/tmp/test_metar_integration.db")
        if self.test_db_path.exists():
            self.test_db_path.unlink()
        self.cache = MetarCache(self.test_db_path)
        self.parser = MetarParser()

    def tearDown(self):
        if self.test_db_path.exists():
            self.test_db_path.unlink()

    @patch('httpx.AsyncClient.get')
    async def test_full_workflow_with_cache(self, mock_get):
        """Test the complete fetch-parse-cache workflow."""
        icao_code = "EFHK"
        raw_metar = "EFHK 021720Z 18012KT 9999 FEW020 12/08 Q1013"

        mock_response = MagicMock()
        mock_response.text = raw_metar
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response

        # First fetch (should call API)
        fetched = await fetch_metar(icao_code)
        parsed = self.parser.parse(fetched)
        self.cache.set(icao_code, fetched, parsed)

        # Second fetch (should use cache)
        cached = self.cache.get(icao_code)
        self.assertIsNotNone(cached)
        self.assertEqual(cached["raw_metar"], raw_metar)
        self.assertEqual(cached["parsed_data"]["station"], "EFHK")

        # Verify API was called only once
        mock_get.assert_called_once()


class TestHumanReadableFormatter(unittest.TestCase):
    """Unit tests for human-readable formatter."""

    def setUp(self):
        self.formatter = HumanReadableFormatter()

    def test_format_wind(self):
        """Test wind formatting."""
        wind = {"direction": 180, "speed_kt": 12}
        result = self.formatter._format_wind(wind)
        self.assertEqual(result, "From 180° at 12 knots")

    def test_format_wind_with_gusts(self):
        """Test wind formatting with gusts."""
        wind = {"direction": 270, "speed_kt": 18, "gust_kt": 25}
        result = self.formatter._format_wind(wind)
        self.assertEqual(result, "From 270° at 18 knots, gusting to 25 knots")

    def test_format_variable_wind(self):
        """Test variable wind formatting."""
        wind = {"direction": "VRB", "speed_kt": 3}
        result = self.formatter._format_wind(wind)
        self.assertEqual(result, "Variable at 3 knots")

    def test_format_visibility(self):
        """Test visibility formatting."""
        self.assertEqual(self.formatter._format_visibility("9999"), "Greater than 10 km (excellent)")
        self.assertEqual(self.formatter._format_visibility("10SM"), "10 statute miles")
        self.assertEqual(self.formatter._format_visibility("5000"), "5.0 km")

    def test_format_clouds(self):
        """Test cloud formatting."""
        clouds = ["FEW020", "BKN050"]
        result = self.formatter._format_clouds(clouds)
        self.assertIn("Few clouds at 2,000 feet", result)
        self.assertIn("Broken clouds at 5,000 feet", result)

    def test_format_temperature(self):
        """Test temperature formatting."""
        result = self.formatter._format_temperature(12)
        self.assertIn("12°C", result)
        self.assertIn("53.6°F", result)

    def test_format_pressure(self):
        """Test pressure formatting."""
        result = self.formatter._format_pressure(1013)
        self.assertIn("1013 hPa", result)
        self.assertIn("inHg", result)


class TestTAFParser(unittest.TestCase):
    """Unit tests for TAF parsing."""

    def setUp(self):
        self.parser = TAFParser()

    def test_parse_basic_taf(self):
        """Test parsing a basic TAF string."""
        taf = "TAF EFHK 021720Z 0218/0318 18012KT 9999 FEW020 BKN050"
        result = self.parser.parse(taf)

        self.assertEqual(result["station"], "EFHK")
        self.assertEqual(result["issue_time"], "021720Z")
        self.assertEqual(result["valid_period"], "0218/0318")
        self.assertIsInstance(result["forecast_periods"], list)

    def test_parse_taf_without_taf_keyword(self):
        """Test parsing TAF without TAF keyword."""
        taf = "EFHK 021720Z 0218/0318 18012KT 9999 FEW020"
        result = self.parser.parse(taf)

        self.assertEqual(result["station"], "EFHK")
        self.assertEqual(result["issue_time"], "021720Z")

    def test_parse_empty_taf(self):
        """Test parsing empty TAF."""
        taf = ""
        result = self.parser.parse(taf)

        self.assertIsNone(result["station"])
        self.assertEqual(result["raw"], "")


class TestTAFFetch(unittest.IsolatedAsyncioTestCase):
    """Integration tests for TAF fetching."""

    @patch('httpx.AsyncClient.get')
    async def test_fetch_taf_success(self, mock_get):
        """Test successful TAF fetch."""
        mock_response = MagicMock()
        mock_response.text = "TAF EFHK 021720Z 0218/0318 18012KT 9999 FEW020"
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response

        result = await fetch_taf("EFHK")
        self.assertIn("TAF EFHK", result)

    @patch('httpx.AsyncClient.get')
    async def test_fetch_taf_not_found(self, mock_get):
        """Test TAF fetch with no data."""
        mock_response = MagicMock()
        mock_response.text = ""
        mock_response.raise_for_status = MagicMock()
        mock_get.return_value = mock_response

        with self.assertRaises(ValueError):
            await fetch_taf("XXXX")


class TestTAFCache(unittest.TestCase):
    """Unit tests for TAF caching."""

    def setUp(self):
        self.test_db_path = Path("/tmp/test_taf_cache.db")
        if self.test_db_path.exists():
            self.test_db_path.unlink()
        self.cache = MetarCache(self.test_db_path)

    def tearDown(self):
        if self.test_db_path.exists():
            self.test_db_path.unlink()

    def test_taf_cache_set_and_get(self):
        """Test setting and getting TAF cache data."""
        icao_code = "EFHK"
        raw_taf = "TAF EFHK 021720Z 0218/0318 18012KT 9999"
        parsed_data = {"station": "EFHK", "issue_time": "021720Z"}

        self.cache.set_taf(icao_code, raw_taf, parsed_data)
        result = self.cache.get_taf(icao_code)

        self.assertIsNotNone(result)
        self.assertEqual(result["raw_taf"], raw_taf)
        self.assertEqual(result["parsed_data"]["station"], "EFHK")

    def test_taf_cache_expiration(self):
        """Test that TAF cache expires after TTL."""
        icao_code = "EFHK"
        raw_taf = "TAF EFHK 021720Z 0218/0318 18012KT 9999"
        parsed_data = {"station": "EFHK"}

        self.cache.set_taf(icao_code, raw_taf, parsed_data)

        # Manually update timestamp to be 31 minutes ago
        conn = sqlite3.connect(self.test_db_path)
        cursor = conn.cursor()
        old_time = (datetime.now() - timedelta(minutes=31)).isoformat()
        cursor.execute(
            "UPDATE taf_cache SET cached_at = ? WHERE icao_code = ?",
            (old_time, icao_code)
        )
        conn.commit()
        conn.close()

        # Should return None as cache is expired
        result = self.cache.get_taf(icao_code)
        self.assertIsNone(result)


if __name__ == "__main__":
    unittest.main()
