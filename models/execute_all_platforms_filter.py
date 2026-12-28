"""
Wrapper aman untuk mencegah skrip legacy menimpa topik EV.
Gunakan tools/cleaning_data.py (atau python run_pipeline.py clean) untuk pembersihan korpus EV.
"""
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from tools.cleaning_data import cleaning_data

if __name__ == "__main__":
    cleaning_data("ALL")
