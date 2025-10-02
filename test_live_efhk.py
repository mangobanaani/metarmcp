#!/usr/bin/env python3
"""
Live integration test using EFHK (Helsinki-Vantaa Airport)
"""

import asyncio
import json
from server import (
    MetarParser, TAFParser, HumanReadableFormatter,
    fetch_metar, fetch_taf
)


async def test_efhk_metar():
    """Test fetching and parsing real METAR for EFHK."""
    print("=" * 60)
    print("Testing METAR for EFHK (Helsinki-Vantaa)")
    print("=" * 60)

    try:
        # Fetch raw METAR
        raw_metar = await fetch_metar("EFHK")
        print(f"\nRaw METAR:\n{raw_metar}\n")

        # Parse METAR
        parser = MetarParser()
        parsed = parser.parse(raw_metar)
        print(f"Parsed METAR:\n{json.dumps(parsed, indent=2)}\n")

        # Format to human-readable
        formatter = HumanReadableFormatter()
        human_readable = formatter.format_metar(parsed)
        print(f"Human-Readable METAR:\n{json.dumps(human_readable, indent=2)}\n")

    except Exception as e:
        print(f"Error: {e}")


async def test_efhk_taf():
    """Test fetching and parsing real TAF for EFHK."""
    print("=" * 60)
    print("Testing TAF for EFHK (Helsinki-Vantaa)")
    print("=" * 60)

    try:
        # Fetch raw TAF
        raw_taf = await fetch_taf("EFHK")
        print(f"\nRaw TAF:\n{raw_taf}\n")

        # Parse TAF
        parser = TAFParser()
        parsed = parser.parse(raw_taf)
        print(f"Parsed TAF:\n{json.dumps(parsed, indent=2)}\n")

    except Exception as e:
        print(f"Error: {e}")


async def main():
    """Run all live tests."""
    await test_efhk_metar()
    print("\n")
    await test_efhk_taf()


if __name__ == "__main__":
    asyncio.run(main())
