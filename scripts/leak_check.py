#!/usr/bin/env python3
"""Thin entry point: see lp/cli.py."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lp.cli import main
sys.exit(main(["leak-check"] + sys.argv[1:]))
