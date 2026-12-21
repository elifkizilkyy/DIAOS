# Document preprocessing for citation claim verification: PDF parsing, chunking, embedding (2025–2026)

Baseline (SemanticCite, arXiv 2511.16198, Sebastian Haan, Univ. of Sydney, Nov 2025), as read from the paper:
- PDF parsing: PyMuPDF (plain text extraction).
- Chunking: recursive splitter, **512 characters** (not tokens, roughly 100–130 tokens) with 50-character overlap, splitting at paragraph, then sentence, then punctuation, then whitespace.
- Embedding: configurable (OpenAI, local SentenceTransformers, custom endpoint). No runtime model is named. Qwen3-Embedding-0.6B is named only in training-data generation.
- Retrieval: ChromaDB cosine top-15 + BM25 top-15, deduplicated, FlashRank (BERT cross-encoder) rerank to the **top 3** passages.
- No retrieval metrics (recall/precision) reported. The authors say the hybrid is better but give no numbers. Text-only: no figures, tables or equations. Falls back to the abstract when full text is missing.
- Source: [arXiv 2511.16198 HTML](https://arxiv.org/html/2511.16198)

## 1. PDF-to-text for scientific papers (GROBID, Nougat, Marker, Docling, MinerU, olmOCR, ...)

### Takeaway
On the 2025–2026 parsing benchmarks, small VLM parsers lead: MinerU2.5, PaddleOCR-VL and dots.ocr score about 91–95 overall on OmniDocBench, against 78 for Marker and 86 for olmOCR. Plain text extractors like PyMuPDF are not even on the leaderboards. For **section structure and the reference list** of born-digital papers, GROBID is still the only tool with measured section and reference F1, but that evidence is from 2023. A good cheap setup is GROBID for structure and references, plus a VLM parser only for tables and equations if needed.

### Cited Findings
- OmniDocBench end-to-end leaderboard (v1.6_full; the README also mentions a v1.7 update dated 2026-04-30). Columns: overall / text edit distance (lower is better) / formula CDM / table TEDS / reading-order edit:
  - MinerU2.5-Pro (VLM, 1.2B): 95.75 / 0.036 / 97.45 / 93.42 / 0.120
  - PaddleOCR-VL-1.5: 94.93 overall. PaddleOCR-VL (0.9B): 94.18 / 0.040 / 95.91 / 90.65 / 0.135
  - MinerU2.5 (1.2B): 93.04 / 0.045 / 95.77 / 87.88 / 0.130
  - Gemini 3 Pro: 92.91. dots.ocr (3B): 90.77. DeepSeek-OCR 2 (3B): 90.25
  - GPT-5.2: 86.59. MinerU-Pipeline (non-VLM): 86.47 (table TEDS 81.88). olmOCR (7B): 85.74
  - Marker: 78.44 (text edit 0.157, table TEDS 65.77, reading order 0.243)
  - Docling, Nougat and GROBID are not in the end-to-end table. — [OmniDocBench README](https://raw.githubusercontent.com/opendatalab/OmniDocBench/main/README.md)
- The MinerU2.5 paper (Sept 2025) reports 90.67 on OmniDocBench (an earlier version) and 75.2 on olmOCR-Bench, against 73.6 for dots.ocr. — [arXiv 2509.22186](https://arxiv.org/pdf/2509.22186)
- olmOCR-Bench (Ai2) runs 7,010 pass/fail unit tests on 1,403 English PDFs. Datalab, the company behind Marker, reports its own runs: Marker 2 (balanced) 76.0% overall (83.5% on born-digital PDFs), MinerU pipeline 72.7% at 0.54 pages/s, Docling 50.3% at 2.1 pages/s. The olmOCR 2 figure of 82.4 is only secondhand. All of these are vendor-run numbers. — [MarkTechPost, Jul 2026](https://www.marktechpost.com/2026/07/24/datalab-marker-v2-vs-mineru-docling-and-liteparse-benchmark-breakdown/); the dots.ocr paper's table gives Marker 70.1 and MinerU 61.5 — [arXiv 2512.02498](https://arxiv.org/pdf/2512.02498)
- **Older (2023):** on academic PDFs, GROBID had the best metadata and reference extraction, and was the only tool with a usable section-extraction F1 (0.74). Docling, Marker and the VLM parsers were not tested. — [Meuschke et al., arXiv 2303.09957](https://arxiv.org/abs/2303.09957)
- An informal test on 10 scholarly PDFs found GROBID much faster than Docling. — [Docling GitHub discussion #622](https://github.com/docling-project/docling/discussions/622)
- Single-document anecdote (2026): Docling and Marker gave about equal text quality, and Marker handled tables better but took about 20 min on a 52-page article against about 33 s for Docling (GPU). — [CUHK econ blog](https://scrp.econ.cuhk.edu.hk/blog/analysis/2026/07/31/pdf-processing.html)
- ColPali authors: for visually rich documents, improving the ingestion (parsing) pipeline raises retrieval quality more than improving the text embedding model. — [ColPali, ICLR 2025, arXiv 2407.01449](https://arxiv.org/html/2407.01449v2)

### Inferences
- PyMuPDF output in the baseline loses the section hierarchy, mixes in headers, footers and the reference list, and garbles tables and equations. Moving to a structure-aware parser is likely the largest preprocessing gain. That matches the ColPali finding, though not on our task.
- DIAOS already runs GROBID for reference and citation extraction (`temporal-worker/src/extraction`). Reusing GROBID's TEI body (`<div><head>` sections, `<p>` paragraphs, `<figure>`/`<table>` captions) on the *cited* paper costs no new dependency and gives section-aware chunks for free.
- MinerU2.5 and PaddleOCR-VL (about 1B parameters, open source) are the best measured options for tables and formulas, but they need a GPU for reasonable speed. Use them only if we target results-table claims.
- Nougat is effectively superseded. It is absent from current leaderboards.

### Gaps
- No 2025–2026 head-to-head benchmark of GROBID versus Docling, Marker or MinerU on section and reference accuracy for born-digital scientific papers.
- No measured olmOCR-Bench scores that Ai2 itself published for all tools on the same version. The available numbers are vendor-run and not directly comparable.
- No study measures how parser choice affects downstream claim-evidence retrieval.

## 2. Chunking strategies and chunk size

### Takeaway
2025–2026 studies agree that simple **structure- or sentence-aware chunks of moderate size** (about 4–8 sentences, or 256–512 tokens) beat both fixed-character splitting and expensive semantic or LLM chunking. The baseline's 512-character chunks (about 100 tokens) are at the small end that these studies find worse. Contextual retrieval (an LLM writes a short document-context line that is prepended to each chunk before embedding) has the best measured gain at moderate cost.

### Cited Findings
- **Stäbler et al. (DLR, COINS 2025):** 90 chunker–embedding configurations across seven arXiv domains (2,520 retrieval runs), with PDFs parsed by PyMuPDF. A sentence splitter with a 512-token window and 200-token overlap gave the best token-level IoU (about 0.099). Sentence splitting "consistently outperforms" semantic splitting (embedding-similarity breakpoints) and fixed token splitting. Larger embedding models were not automatically better, and bge-m3 and nomic-embed-text were best across domains. Computer science and astrophysics scored lowest (IoU 0.03–0.04). — [COINS 2025 paper PDF](https://elib.dlr.de/221921/1/COINS_CAMERA_READY_IEEE_APPROVED.pdf)
- **Shaukat et al. (arXiv 2603.06976, Mar 2026):** 36 strategies, six domains, five embedding models. Paragraph Group Chunking scored nDCG@5 about 0.459 (Hit@5 about 59%), Dynamic Token Size 0.441, LLM boundary detection 0.415. The fixed-character baseline scored at most 0.244 (Precision@1 about 2–3%). Very small or very large chunks performed poorly. Paragraph grouping was also among the cheapest (6.3 s chunking, about 0.9 GB RAM), while LLM-based chunkers needed about 5.4–5.7 GB. Domain scores: physics 0.648, health 0.621, biology 0.534. bge-m3 was the best embedder (mean nDCG@5 0.456). — [arXiv 2603.06976](https://arxiv.org/html/2603.06976)
- **Zhou et al. (arXiv 2602.16974, Feb 2026, reproducibility study):** the best chunking is task-dependent. Simple structure-based methods beat LLM-guided ones for retrieval across a corpus, while LumberChunker (LLM-chosen boundaries) won for retrieval within one document. — [arXiv 2602.16974](https://arxiv.org/html/2602.16974v1)
- **Merola & Singh (ECIR 2025 workshop, arXiv 2504.19754):** contextual retrieval preserves meaning better but costs more compute. Late chunking (embed the whole document once, then pool token vectors per chunk) is cheaper but loses relevance and completeness. Numbers are not in the abstract. — [arXiv 2504.19754](https://arxiv.org/abs/2504.19754)
- **Anthropic Contextual Retrieval (Sept 2024, older):** the datasets included arXiv and science papers. Measured top-20 retrieval failure (1 − recall@20) fell from 5.7% to 3.7% with contextual embeddings (−35%), to 2.9% when contextual BM25 was added (−49%), and to 1.9% with reranking on top (−67%). Reranking took the top 150 and kept 20, and 20 chunks beat 10 or 5. One-time cost was about $1.02 per million document tokens with prompt caching (Claude 3 Haiku, about 50–100 tokens of context per chunk). — [Anthropic](https://www.anthropic.com/news/contextual-retrieval)
- **Granularity for attribution (Wang, Zhang, Van Durme, Khashabi, JHU, arXiv 2604.01432, 2026):** forcing sentence-level citations lowers attribution quality by 16–276% compared with the best granularity. Citation F1 peaks at about 4–8 sentences per unit and falls at 16–32. Multi-hop QA peaks at 4, summarization at 16. Example: Llama-70B F1 rose from 0.398 (2 sentences) to 0.677 (4 sentences). The data is LongBench-Cite, not scientific papers. — [arXiv 2604.01432](https://arxiv.org/html/2604.01432v2)
- **SEEK (2026)** on fact-checking: shorter evidence units reduce noise but fragment context, and longer units keep context but add noise. It proposes adaptive chunking. — [arXiv 2605.26755](https://arxiv.org/pdf/2605.26755)
- **Abstract first (DeepSciVerify):** starting with the cited abstract and escalating to full text only when it is insufficient settled 67.0% of cases at the abstract level, with 86.7 Micro-F1 on SCitance. — [search snippet, arXiv 2605.27710](https://arxiv.org/html/2605.27710) (only the snippet was read, not the full paper)

### Inferences
- The best evidence-backed change is to chunk by GROBID paragraphs (merging short ones to about 4–8 sentences, or about 256–512 tokens, with roughly 1 sentence of overlap) instead of 512 characters. Small chunks split claims and results across boundaries, and top-3 after reranking then often misses half the evidence.
- Prepend a cheap context header to every chunk before embedding and BM25: `paper title > section heading > (sub)section`. This is a deterministic, LLM-free form of contextual retrieval. LLM-written context is the measured upgrade (−35% to −49% retrieval failures) if the budget allows.
- Semantic (embedding-breakpoint) chunking and LLM chunking are not worth the cost here. 2025–2026 evidence does not show them beating sentence or paragraph splitting.
- Raise the final top-k from 3 to about 5–10 (Anthropic found 20 > 10 > 5), and/or return neighbouring chunks of each hit (small-to-big retrieval), so evidence that spans two chunks survives.
- Proposition-level chunking was not measured in any 2025–2026 study found here. The granularity paper suggests single-sentence or proposition units are too fine for attribution.

### Gaps
- No 2025–2026 study measures chunking specifically for *citation claim → cited-paper evidence* retrieval. All findings transfer from general or arXiv-QA retrieval.
- Merola & Singh's numeric results and datasets were not extracted.
- No measured 2025–2026 comparison of proposition chunking against paragraph chunking was found.

## 3. Embedding models for scientific text

### Takeaway
Among open models, Qwen3-Embedding (0.6B/4B/8B, Apache-2.0, 32K context) leads MTEB retrieval in 2025. The 0.6B model is the practical pick for a student GPU or CPU budget. bge-m3 (0.6B) won the two independent chunking studies above and also gives sparse and multi-vector outputs. Per-dataset SciFact and SCIDOCS scores were not verified.

### Cited Findings
- MTEB (English v2) retrieval average / MMTEB retrieval, from the Qwen3-Embedding report (Jun 2025): Qwen3-Emb-8B 69.44 / 70.88; Qwen3-Emb-4B 68.46 / 69.60; Qwen3-Emb-0.6B 61.83 / 64.64; Gemini Embedding 64.35 / 67.71; NV-Embed-v2 (7.8B) 62.84 / 56.72; gte-Qwen2-7B 58.09 / 60.08; multilingual-e5-large-instruct 53.47 / 57.12; BGE-M3 — / 54.60; OpenAI text-embedding-3-large — / 59.27 (MTEB English mean 66.43). Qwen3 models are Apache-2.0 with 32K context. — [arXiv 2506.05176](https://arxiv.org/html/2506.05176v3)
- On arXiv-domain chunk retrieval, bge-m3 and nomic-embed-text were best, and larger models were not automatically better. Embedding cost on an RTX 4090 is about 22 GPU-seconds per 1,000 chunks for bge-m3 and about 12–14 for OpenAI text-embedding-3. — [Stäbler et al. 2025](https://elib.dlr.de/221921/1/COINS_CAMERA_READY_IEEE_APPROVED.pdf)
- bge-m3 had the best mean nDCG@5 (0.456) of five embedders in the 36-strategy study, and chunking and embedding gains added up. — [arXiv 2603.06976](https://arxiv.org/html/2603.06976)
- Anthropic found Voyage and Gemini embeddings the best among those they tested. — [Anthropic](https://www.anthropic.com/news/contextual-retrieval)

### Inferences
- Qwen3-Embedding-0.6B (instruction-aware: prefix the query with a task instruction such as "Given a citing sentence, retrieve the passage of the cited paper that supports or refutes it") or bge-m3 are the sensible defaults. Both are open, small, and run on CPU for a few hundred papers.
- Keep the BM25 hybrid. Numbers, dataset names and method names in claims match better lexically than semantically.
- The Qwen3-Reranker-0.6B is a likely upgrade over FlashRank's small BERT reranker, but this was not measured for our task.

### Gaps
- Verified SciFact and SCIDOCS nDCG@10 per model (Qwen3, NV-Embed-v2, jina-v3/v4, SPECTER2, voyage) were not obtained. The MTEB leaderboard page was not fetched. Note that SPECTER2 is built for paper-level (title and abstract) similarity, not passage retrieval. That comes from general knowledge and was not verified here.
- jina-embeddings-v3/v4 and voyage scores were not found in primary sources.

## 4. Multi-vector / late interaction (ColBERT, ColPali) vs single-vector

### Takeaway
ColPali-style page-image retrieval clearly beats text pipelines on visually rich page retrieval (ViDoRe), but it returns whole pages, not passages, and needs a GPU. For a claim verifier that must cite an evidence passage, a good text parse with single-vector + BM25 + reranker is the simpler fit. Page-image retrieval is optional, only for figure- or table-based claims.

### Cited Findings
- ColPali (ICLR 2025) "significantly outperforms" all other systems on ViDoRe, a page-level benchmark of 10 domain datasets. — [arXiv 2407.01449](https://arxiv.org/html/2407.01449v2); its training was fully reproduced at SIGIR 2025 — [arXiv 2505.07730](https://ar5iv.labs.arxiv.org/html/2505.07730)
- The ViDoRe V3 authors (2026) note that text-only pipelines often ignore tables and charts. — [arXiv 2601.08620](https://arxiv.org/html/2601.08620v2)

### Inferences
- bge-m3's built-in ColBERT-style multi-vector mode is a cheap way to try late interaction on text chunks without a new model.

### Gaps
- No 2025–2026 head-to-head of ColPali/ColQwen against parse-and-embed on scientific papers was found, and ColBERTv2 was not checked for SciFact.

## 5. Tables, figures and numeric results

### Takeaway
Claims about results are the hardest case. LLMs often get table-claim labels right but cannot point to the right cells, and figure-based verification stays hard. Parse tables into structured text (Markdown or HTML) and keep captions with them as their own chunks.

### Cited Findings
- SciTab (2023, older): 1,225 claims from real papers needing compositional reasoning over tables. All models except GPT-4 were near random. — [arXiv 2305.13186](https://arxiv.org/abs/2305.13186)
- Table-Text Alignment (Findings of EMNLP 2025) adds cell-level human rationales to SciTab. Most LLMs predict correct labels but fail to recover human-aligned rationales (supporting cells). — [ACL Anthology](https://aclanthology.org/2025.findings-emnlp.135.pdf)
- SciClaimEval (2026) is a cross-modal (table and figure) claim-verification dataset. Figure-based verification remains especially hard for all models. — [arXiv 2602.07621](https://arxiv.org/html/2602.07621v1)
- Table parsing quality differs widely: OmniDocBench table TEDS is 93.4 (MinerU2.5-Pro), 90.7 (PaddleOCR-VL), 83.0 (olmOCR) and 65.8 (Marker). — [OmniDocBench](https://raw.githubusercontent.com/opendatalab/OmniDocBench/main/README.md)
- The baseline cannot process figures, tables or equations (stated limitation). — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)

### Inferences
- Index each table as one chunk: caption + header row + rows as Markdown, with section context prepended. Index figure captions as their own chunks too. GROBID already gives captions and coarse table text.
- Because a label can be right while the evidence is wrong (Table-Text Alignment), a verdict citing a table should store the table chunk as evidence. Table claims that cannot be checked should become `could_not_verify`, not `supported`.

### Gaps
- No measured study of retrieval recall for numeric or result claims under different table representations was found.

## 6. Pitfalls of naive chunking for claim verification

### Takeaway
Fixed small character chunks split claims and evidence, drop the section context ("in our ablation, ..."), and let references, appendix and boilerplate compete in retrieval. Each has a cheap structural fix.

### Cited Findings
- Fixed-character chunking had Precision@1 of about 2–3% against about 24% for paragraph grouping. — [arXiv 2603.06976](https://arxiv.org/html/2603.06976)
- Units that are too fine break semantic dependencies, and too-large units dilute recall (k = 16 and above). — [arXiv 2604.01432](https://arxiv.org/html/2604.01432v2)
- Chunks lacking document context fail retrieval, and adding context cut failures by 35–49%. — [Anthropic](https://www.anthropic.com/news/contextual-retrieval)
- PyMuPDF-style text extraction from arXiv PDFs gave the lowest IoU for computer science and astrophysics (heavy equations), at 0.03–0.04. — [Stäbler et al. 2025](https://elib.dlr.de/221921/1/COINS_CAMERA_READY_IEEE_APPROVED.pdf)
- Abstracts alone are sometimes insufficient even when the paper contains the evidence. — [arXiv 2605.27710](https://arxiv.org/html/2605.27710) (snippet only)

### Inferences
- Drop the bibliography, and tag the acknowledgements and appendix with section labels (the appendix may hold real evidence, so tag it rather than drop it). Strip running headers, footers and page numbers. All of this is trivial with GROBID TEI.
- Keep the abstract as its own chunk and always include it in the candidates.
- Silent-failure risk (DIAOS S-scenarios): if parsing returns empty or near-empty text (scanned PDF, GROBID timeout), the pipeline must report `could_not_verify`, not search an empty index and return `not_found`. Add a minimum extracted-text-length check.

### Gaps
- No measured comparison of with-references against without-references indexing for claim retrieval was found.
