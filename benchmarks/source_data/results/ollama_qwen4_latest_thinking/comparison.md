# Thinking-level comparison

Panel extraction with `ollama/qwen4:latest`, seed 42, temperature 0.1, context 262144 tokens and output limit 196608 tokens.

## Both papers

| Level | Matched / reference | Panel recall | Curve recall | Exact-property precision | Strict accuracy | Grid MAPE |
|---|---:|---:|---:|---:|---:|---:|
| low | 18/20 | 100.00% | 90.00% | 73.68% | 56.00% | 1.78% |
| medium | 18/20 | 87.50% | 90.00% | 66.67% | 46.15% | 1.26% |
| xhigh | 19/20 | 100.00% | 95.00% | 80.00% | 66.67% | 2.02% |

## 10.1038/s41467-026-76953-y

| Level | Matched / reference | Panel recall | Curve recall | Exact-property precision | Strict accuracy | Grid MAPE |
|---|---:|---:|---:|---:|---:|---:|
| low | 9/10 | 100.00% | 90.00% | 70.00% | 53.85% | 1.81% |
| medium | 8/10 | 75.00% | 80.00% | 50.00% | 28.57% | 2.46% |
| xhigh | 10/10 | 100.00% | 100.00% | 72.73% | 61.54% | 2.39% |

## 10.1038/s41467-026-77667-x

| Level | Matched / reference | Panel recall | Curve recall | Exact-property precision | Strict accuracy | Grid MAPE |
|---|---:|---:|---:|---:|---:|---:|
| low | 9/10 | 100.00% | 90.00% | 77.78% | 58.33% | 1.45% |
| medium | 10/10 | 100.00% | 100.00% | 80.00% | 66.67% | 1.01% |
| xhigh | 9/10 | 100.00% | 90.00% | 88.89% | 72.73% | 1.17% |

Median grid MAPE on the same 14 unambiguously matched workbook curves. Time sums the original figure extraction durations, including retries.

| Level | Paired grid MAPE | Readable figures / attempted | Extraction seconds |
|---|---:|---:|---:|
| low | 1.97% | 3/3 | 504.4 |
| medium | 1.26% | 3/3 | 533.1 |
| xhigh | 1.60% | 3/3 | 2173.4 |
