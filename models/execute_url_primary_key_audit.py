"""
Wrapper aman audit deduplikasi berbasis URL kanonik untuk korpus Elektrifikasi Kendaraan.
Mendelegasikan langsung ke tools/cleaning_data.py agar 100% konsisten dengan aturan TA EV.
"""
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from tools.cleaning_data import cleaning_data

if __name__ == "__main__":
    cleaning_data("ALL")
