# Thinking-level comparison

Panel extraction with `ollama/qwen3.8:27b`, seed 42, temperature 0.1, context 262144 tokens and output limit 65536 tokens.

## Both papers

| Level | Matched / reference | Panel recall | Curve recall | Exact-property precision | Strict accuracy | Grid MAPE |
|---|---:|---:|---:|---:|---:|---:|
| low | 12/20 | 75.00% | 60.00% | 64.71% | 42.31% | 0.76% |
| medium | 15/20 | 87.50% | 75.00% | 57.89% | 39.29% | 0.76% |
| xhigh | 19/20 | 100.00% | 95.00% | 80.95% | 70.83% | 1.47% |

## 10.1038/s41467-026-76953-y

| Level | Matched / reference | Panel recall | Curve recall | Exact-property precision | Strict accuracy | Grid MAPE |
|---|---:|---:|---:|---:|---:|---:|
| low | 4/10 | 50.00% | 40.00% | 80.00% | 36.36% | 1.22% |
| medium | 6/10 | 75.00% | 60.00% | 50.00% | 28.57% | 2.10% |
| xhigh | 10/10 | 100.00% | 100.00% | 80.00% | 66.67% | 2.28% |

## 10.1038/s41467-026-77667-x

| Level | Matched / reference | Panel recall | Curve recall | Exact-property precision | Strict accuracy | Grid MAPE |
|---|---:|---:|---:|---:|---:|---:|
| low | 8/10 | 100.00% | 80.00% | 58.33% | 46.67% | 0.76% |
| medium | 9/10 | 100.00% | 90.00% | 63.64% | 50.00% | 0.76% |
| xhigh | 9/10 | 100.00% | 90.00% | 81.82% | 75.00% | 1.17% |

Median grid MAPE on the same 9 unambiguously matched workbook curves. Time sums the original figure extraction durations, including retries.

| Level | Paired grid MAPE | Readable figures / attempted | Extraction seconds |
|---|---:|---:|---:|
| low | 1.18% | 3/3 | 1569.9 |
| medium | 1.42% | 3/3 | 1505.4 |
| xhigh | 1.84% | 3/3 | 1894.7 |
