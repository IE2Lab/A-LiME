"""Tables: locate them in a paper and read them into measurement records.

``extract_tables`` finds every table — parsing publisher XML markup directly,
or locating and rendering the region of a PDF page — and ``mine_table`` turns
one into the records defined in ``libs.records``.
"""

from .extract import TableSource, extract_tables
from .miner import mine_table

__all__ = ["TableSource", "extract_tables", "mine_table"]
