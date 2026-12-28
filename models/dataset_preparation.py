"""
Dataset Preparation & Preprocessing Pipeline for IndoBERT Sentiment Analysis
Tugas Akhir: Integrasi IndoBERT dan Multiplatform Social Network Analysis sebagai Sistem Marketing Intelligence pada Riset Opini Publik Elektrifikasi Kendaraan di Indonesia
"""

import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

from tools.cleaning_data import cleaning_data

if __name__ == "__main__":
    cleaning_data("ALL")
