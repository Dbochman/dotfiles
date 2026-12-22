#!/usr/bin/env python3
"""Retired entry point for callers that bypassed the CLI wrapper."""
if __name__ == "__main__":
    print('{"error":"fi_retired"}')
    raise SystemExit(1)
