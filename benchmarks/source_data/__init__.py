"""Source-Data benchmark: score digitized figures against publisher-supplied data.

Nature Portfolio journals require a "Source Data" workbook with the numbers
behind every plotted panel. Those numbers are the authors' own, so they are
ground truth for figure digitization at no annotation cost. The package
collects article figures and workbooks (``collect``), reads the workbooks
into canonical series (``parse``), digitizes the figures with the pipeline's
VLM digitizer (``digitize``) and scores the two against each other
(``score``). See README.md.
"""
