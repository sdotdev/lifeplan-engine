#!/usr/bin/env python3
"""Single entry point: lifeplan.py {validate|ics|stats|nudges|leak-check|checkin|replan} VAULT ..."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from lp.cli import main
sys.exit(main())
