# SemanticCite (arXiv 2511.16198): pipeline and critical review

Sources used. Paper: arXiv HTML v1 https://arxiv.org/html/2511.16198v1 (read in full). Released code: https://github.com/sebhaan/semanticcite (cloned at commit 813848c, 2025-11-21; `src/citecheck.py`). Released dataset: https://huggingface.co/datasets/sebsigma/SemanticCite-Dataset (downloaded `SemanticCite_dataset.json` and analysed it myself). Citing papers from the Semantic Scholar API.
Section numbers (§) refer to the paper. "Code" means the released repo. Points marked **[my analysis]** are my own computations on the released dataset. Points marked **[inference]** are my interpretation and are not stated by the author.

## Bibliographic facts

### Takeaway
"SemanticCite: Citation Verification with AI-Powered Full-Text Analysis and Evidence-Based Reasoning". Single author: Sebastian Haan, University of Sydney. arXiv preprint only (v1, 20 Nov 2025, 21 pages, cs.CL/cs.DL). It is not peer-reviewed. Code (MIT), two fine-tuned models and the 1,111-item dataset (CC BY-NC 4.0) are released.

### Cited Findings
- arXiv 2511.16198, submitted 20 Nov 2025. Only v1 exists. Comment: "21 pages, 4 figures". No venue is listed. Primary cs.CL, cross-listed cs.DL. — [arXiv abstract page](https://arxiv.org/abs/2511.16198)
- The author is Sebastian Haan, The University of Sydney. The repo is https://github.com/sebhaan/semanticcite and the demo is the HF Space sebsigma/semanticcite. — [arXiv HTML](https://arxiv.org/html/2511.16198v1)
- Models on Hugging Face: `sebsigma/SemanticCite-Refiner-Qwen3-1B`, a LoRA on Qwen3-1.7B for claim cleaning, and `sebsigma/SemanticCite-Checker-Qwen3-4B`, a LoRA on Qwen3-4B for classification. Both are MIT and both have GGUF builds. — [HF models API](https://huggingface.co/api/models?author=sebsigma)
- Dataset: `sebsigma/SemanticCite-Dataset`, 1,111 entries, CC BY-NC 4.0. — [HF dataset](https://huggingface.co/datasets/sebsigma/SemanticCite-Dataset)
- Precursor: an NVIDIA developer blog post by the same author with co-authors, "Developing an AI-powered tool for automatic citation validation using NVIDIA NIM" (paper ref [12]). The paper cites it as support for the four-class scheme. — [arXiv HTML §2.2](https://arxiv.org/html/2511.16198v1); [NVIDIA blog](https://developer.nvidia.com/blog/developing-an-ai-powered-tool-for-automatic-citation-validation-using-nvidia-nim)
- The data-collection and training-data-generation code (Semantic Scholar crawling, LLM citation selection, GPT-4.1 labelling, QLoRA training) is **not** in the repo. The repo has only the inference pipeline (`citecheck.py`), a Streamlit app, `retrieval_utils.py`, `security_utils.py` and tests. — [GitHub repo](https://github.com/sebhaan/semanticcite)

### Inferences
- **[inference]** The work is a single-author preprint with no peer review. Its strongest claims ("first comprehensive" full-text verifier, "comparable to large commercial systems") have not been independently checked.

### Gaps
- I found no peer-reviewed venue version as of Dec 2026.

## Phase 1: Document preprocessing (PDF parsing, chunking, embeddings)

### Takeaway
PDFs are turned into flat text with PyMuPDF and then split into 512-character chunks with 50-character overlap. There is no handling of sections, tables, figures or the reference list. The embedding model is configurable, and the model named for training data is different from the model the code uses by default.

### Cited Findings
- "Document processing begins with text extraction using PyMuPDF for PDF files, followed by recursive text splitting into 512-character chunks with 50-character overlap", using hierarchical separators (paragraph, sentence, punctuation, whitespace). — [§3.1, §3.3](https://arxiv.org/html/2511.16198v1)
- Code: `RecursiveCharacterTextSplitter(chunk_size=512, chunk_overlap=50, separators=["\n\n","\n",". ","? ","! "," ",""])`. The PDF text is `"".join(page.get_text())` over all pages. — [citecheck.py](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- Chunk metadata is only `chunk_id` (an index) and `source: "reference_document"`. There is no page number, section or character offset. — [citecheck.py `_prepare_reference`](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- Chunks are stored in an in-memory Chroma collection, one per check, with cosine similarity. — [§3.3](https://arxiv.org/html/2511.16198v1); [citecheck.py](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- Embedding model: the paper names "Qwen3-Embedding-0.6B" for training-data generation (§4.2). It says embeddings are configurable across "OpenAI, local SentenceTransformers, or custom endpoints" (§3.1). The code defaults are `text-embedding-3-small` (OpenAI provider) and `all-mpnet-base-v2` (local provider). — [§4.2, §3.1](https://arxiv.org/html/2511.16198v1); [citecheck.py](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- Inputs can be a PDF, TXT or Markdown upload, or a URL download (§3.5). The URL downloader only logs a warning when the content type is not PDF and carries on. — [§3.5](https://arxiv.org/html/2511.16198v1); [citecheck.py `download_pdf_from_url`](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- In CLI `main()`, a PDF that fails to open is logged ("Skipping document...") and the function returns `None`. — [citecheck.py](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- The author lists the text-only limitation: "reliance on text-based analysis limits applicability to multimodal citations involving figures, tables, or mathematical expressions". — [§5.2](https://arxiv.org/html/2511.16198v1)
- **[my analysis]** Dataset snippets show extraction artefacts. Example: a retrieved snippet mixes body text with a figure caption ("...implying that there\nFIG. 4. Kissinger plot from which..."). — [HF dataset](https://huggingface.co/datasets/sebsigma/SemanticCite-Dataset)

### Inferences
- **[inference]** Nothing removes the bibliography. A crude regex count of my own found 10 UNSUPPORTED dataset items where all 3 evidence snippets look like reference-list text. So the 3 evidence slots can be spent on the bibliography.
- **[inference]** A 512-character chunk is about 80–100 words. That is often less than one claim plus its qualifiers, and tables get flattened into token soup. This is directly relevant to the PARTIALLY_SUPPORTED label, which depends on caveats that may sit in a neighbouring chunk.
- **[inference]** The evidence "location" is a chunk index, not a page or character span, so a human cannot easily check it against the PDF.
- **[inference]** The training snippets came from Qwen3-Embedding-0.6B, while the default inference embeddings are mpnet or OpenAI. The fine-tuned classifier therefore sees a different evidence distribution in use than in training.

### Gaps
- No evaluation of parsing quality (for example, failed or garbled extractions). No count of how many reference PDFs failed.

## Phase 2: Retrieval (BM25 + dense, fusion, top-k)

### Takeaway
Dense retrieval (top-15) and BM25 (top-15) are concatenated and deduplicated by exact text. There is **no score fusion** (no RRF or weighting). In code, the list is cut to the first 20 candidates with dense results first. Retrieval is never evaluated, and the claim that the hybrid is "superior" has no experiment behind it.

### Cited Findings
- Dense retrieval returns "the 15 most semantically relevant chunks". BM25 "retrieves an additional 15 chunks". — [§3.3](https://arxiv.org/html/2511.16198v1)
- Code: `all_docs = dense_docs + sparse_docs`, deduplicated by `page_content`, then `candidates = unique_docs[:min(20, len(unique_docs))]`. — [citecheck.py `_get_relevant_chunks_hybrid`](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- The query is the LLM-cleaned claim, not the raw citing sentence (`check_citation` calls `_process_citation` before retrieval). — [citecheck.py](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- Failures are swallowed. If dense retrieval throws, the code logs "Continuing with BM25 only". If BM25 throws, it logs "Falling back to dense retrieval only". In both cases the run goes on and the output has no flag for it. — [citecheck.py](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- The paper says "The hybrid approach demonstrates superior performance compared to individual methods" (§3.3) and repeats it in §5.1. No retrieval metric or dense/BM25/hybrid ablation is reported anywhere in §4. — [§3.3, §4.5, §5.1](https://arxiv.org/html/2511.16198v1)

### Inferences
- **[inference]** Dense results come first and are always kept (15 of them), so at most 5 BM25-only chunks reach the reranker, fewer when the lists overlap. The "hybrid" is therefore mostly dense plus a few BM25 additions. This is a code-level detail that the paper does not state.
- **[inference]** The only "evidence" for hybrid superiority is the general literature the paper cites ([22–24]), not measurements on this task.

### Gaps
- No retrieval recall, no oracle-evidence experiment, and no measurement of how often the supporting passage is in the top-3.

## Phase 3: Neural reranking

### Takeaway
FlashRank, a BERT-based cross-encoder (the code default is `ms-marco-MultiBERT-L-12`), reranks the candidates. The paper says the top 3 are kept. The released code instead keeps up to 5 with a 0.95 score threshold, so it can pass **zero** evidence snippets to the classifier.

### Cited Findings
- The paper: "Neural Reranking applies FlashRank cross-encoder optimisation ... BERT-based cross-encoders ... selects the top 3 most relevant passages." — [§3.3](https://arxiv.org/html/2511.16198v1)
- Code default reranker: `Ranker(model_name="ms-marco-MultiBERT-L-12")`. — [citecheck.py `_get_flashrank_ranker`](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- Code: `check_citation` passes `relevance_threshold=0.5, max_chunks=5`, but the function then hard-codes `sigmoid_threshold = 0.95`. A chunk is kept only if `score >= 0.95` and fewer than 5 have been kept. If FlashRank throws, it falls back to `candidates[:max_chunks]` (dense order) and only logs the error. — [citecheck.py](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- **[my analysis]** Every one of the 1,111 dataset items has exactly 3 snippets, which matches the paper's "top 3". All items have a best snippet score of at least 0.5, and fewer than 1% have any snippet below 0.5. — [HF dataset](https://huggingface.co/datasets/sebsigma/SemanticCite-Dataset)

### Inferences
- **[inference]** The training/evaluation setup (always 3 snippets) differs from the released inference code (0–5 snippets with a 0.95 threshold). The reported numbers therefore do not describe the shipped system.
- **[inference]** When no chunk passes 0.95, the classifier gets an empty snippet list. The prompt defines UNSUPPORTED as "Not found in source", so this setup likely produces UNSUPPORTED for "retrieval found nothing". That is exactly the "evidence not found" versus "not supported" confusion.

### Gaps
- There is no ablation with and without reranking, and no study of the cut-off (k=3 versus other values).

## Phase 4: LLM cleaning of the citing sentence

### Takeaway
An LLM rewrites the citing sentence into a stand-alone "fact-centric" claim. It removes markers and author attributions, converts to passive voice and keeps the numbers. Quality is measured only by character-set Jaccard similarity to GPT-4.1's rewrite. That metric cannot detect changes in meaning.

### Cited Findings
- The operations are: remove reference markers, author attributions and publication identifiers, and preserve numbers. "Smith et al. found that X" becomes "X was found" (passive voice). Example: "Smith et al. (2020) found that exercise reduces cardiovascular risk by 30%" becomes "Exercise reduces cardiovascular risk by 30%". — [§3.1, §3.4](https://arxiv.org/html/2511.16198v1)
- The full prompt in the code: "Process this citation by: 1. Removing any reference markers, author names, publication identifiers or citations ... 2. Converting author-centered statements to fact-centered statements (often using passive voice) 3. Maintaining all numerical values, specific metrics, and factual details 4. Ensuring the claim stands alone as a verifiable statement ... Return only the processed claim". — [citecheck.py `_process_citation`](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- Models: GPT-4.1 (gpt-4.1-2025-04-14) made the ground-truth rewrites. Qwen3 1.7B/4B/8B were fine-tuned with QLoRA (r=16, alpha=32, all attention and MLP projections, 4-bit, 2 epochs, LR 2×10⁻⁴, 1,024-token sequences). Inputs average 49.2 tokens and outputs 38.8. The released "Refiner" is the 1.7B model. — [§4.2, §4.3](https://arxiv.org/html/2511.16198v1); [HF models](https://huggingface.co/api/models?author=sebsigma)
- Results (Table 1, n=112): 100% valid outputs. Character similarity 93.32% (1.7B), 94.15% (4B), 94.30% (8B). Length difference +0.4/+0.4/+0.1 words. — [Table 1](https://arxiv.org/html/2511.16198v1)
- Metric definition: "convert both texts to lowercase, remove spaces, create sets of unique characters, and calculate Jaccard similarity" (§4.4.2). — [§4.4.2](https://arxiv.org/html/2511.16198v1)
- Temperature: the paper says "deterministic citation processing using zero temperature" (§3.1). The code defaults are `temperature: 0.7` for the openai, claude, gemini and local providers, and 0.7 in the Streamlit app. — [§3.1](https://arxiv.org/html/2511.16198v1); [citecheck.py](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- The claim-normalization paper (He et al., 2026) argues that using the raw claim as the retrieval query (citing Haan 2025) causes "scope mismatch, perspective mismatch, and proposition entanglement". — [arXiv 2608.30145](https://arxiv.org/abs/2608.30145)

### Inferences
- **[inference]** Character-set Jaccard compares *sets of distinct letters*. Almost any two English sentences of about 25 words share nearly all of a–z, so scores above 88% are expected even for unrelated sentences. The metric says nothing about whether a quantity, qualifier, negation or scope changed. The preprocessing results in Table 1 are therefore close to uninformative.
- **[inference]** Removing attribution can change what is being verified. Dataset example: "According to the pragmatist philosopher Charles Sanders Pierce, abduction is a third way of making inferences..." becomes "Abduction is recognized as a third mode of inference...". The citation claimed what *Peirce said*, and the cleaned claim asserts the idea itself as fact. Hedges ("suggested", "may") can be lost in the same way.
- **[inference]** Only one cleaned claim is produced per citing sentence. There is no splitting into atomic sub-claims, so sentences with several propositions go to the classifier as one claim. That pushes results toward PARTIALLY_SUPPORTED.
- **[inference]** The classifier sees only the cleaned claim (`_analyze_support(claim, ...)`), not the original sentence. An error in the cleaning step therefore propagates without any trace. The original `citation_text` is kept in the output, but nothing checks the two against each other.

### Gaps
- No human check that the meaning was preserved, no error taxonomy for the rewrite, and no ablation of verifying with versus without cleaning.

## Phase 5: LLM classification (labels, model, prompt, aggregation)

### Takeaway
One LLM call classifies the cleaned claim, the snippets and optional metadata (up to 3,000 characters of title, abstract and so on) into SUPPORTED, PARTIALLY_SUPPORTED, UNSUPPORTED or UNCERTAIN. It returns JSON with reasoning and a self-reported confidence between 0 and 1. There is no aggregation, no self-consistency and no deterministic override. In code, any LLM or parse error becomes the verdict UNCERTAIN with confidence 0.0.

### Cited Findings
- Label definitions (§3.2.1): SUPPORTED means "complete alignment". PARTIALLY_SUPPORTED means "core claims present ... but lack critical nuances". UNSUPPORTED means "absent from, contradicted by, or significantly misrepresent". UNCERTAIN means "insufficient evidence, unclear claim-reference relationships, or inadequate verification context". — [§3.2.1](https://arxiv.org/html/2511.16198v1)
- The prompt in the code: "Analyze how well the following citation is supported by the reference text snippets." It then gives the citation, the optional "Reference Document Information" and the snippets as JSON, followed by: "SUPPORTED - Full alignment ... PARTIALLY_SUPPORTED - Core claim supported but missing critical information or oversimplified; UNSUPPORTED - Not found in source, contradicts reference, or misrepresentation; UNCERTAIN - Ambiguous claims, insufficient context, or unable to verify". Output fields are classification, reasoning and confidence_score. Local models get a simpler JSON schema. — [citecheck.py `_analyze_support`](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- The paper says "Instructions emphasise objective evaluation based on textual evidence rather than general knowledge or assumptions" (§3.4). That wording does not appear in the released prompt. — [§3.4](https://arxiv.org/html/2511.16198v1); [citecheck.py](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- Error handling in the code: an exception in the LLM call or JSON parsing returns `("UNCERTAIN", {"summary": "Error occurred during analysis", ...}, 0.0)`. — [citecheck.py `_analyze_support`](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- Training the classifier: GPT-4.1 labels. Qwen3 1.7B/4B/8B with QLoRA. Sequence length 4,608. Inputs average 810.9 tokens and outputs 178.5. Nested JSON is flattened and an Alpaca template is used. 90:10 stratified split. — [§4.2, §4.3](https://arxiv.org/html/2511.16198v1)
- Default cloud models in the code: `gpt-4.1-mini`, `claude-sonnet-4-20250514`, `gemini-2.5-flash`. Local: `ollama/SemanticCite-Checker-Qwen3-4B`. — [citecheck.py](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- Multi-reference citations are evaluated "each referenced source individually rather than assessing their collective evidential support" (§5.2). The dataset includes only contexts that contain "a single reference" (§4.1.3). — [§4.1.3, §5.2](https://arxiv.org/html/2511.16198v1)

### Inferences
- **[inference]** UNCERTAIN mixes three different things: genuine ambiguity, "unable to verify", and *system failure* (the code's error fallback). A downstream user cannot tell an API outage from a hard case.
- **[inference]** The final verdict rests entirely on the LLM's word. There is no deterministic check, for example that a quoted number in the claim actually occurs in a snippet, even though the paper stresses numerical claims (27% of citations, §4.1.2 and the dataset card).

### Gaps
- The paper does not reproduce the exact GPT-4.1 labelling prompt, and the code that generated the data is not released.

## Evaluation: data, annotation, metrics, baselines, results

### Takeaway
The test set has 112 items. All labels come from GPT-4.1, with no human annotation and no agreement study. The "commercial-comparable" claim means agreement with GPT-4.1, not accuracy. The best model reaches 66% standard accuracy and about 50% macro-F1. A trivial majority-class predictor would score about 80% on the headline weighted-accuracy metric **[my analysis]**, which is nearly as high as the reported models.

### Cited Findings
- Data pipeline: papers from Semantic Scholar across 8 fields (CS, Medicine, Chemistry, Biology, Materials Science, Physics, Geology, Psychology), 2019–2023, open access, with citation and reference thresholds (≥10 and ≥5 in the source). Citation-rate bins Low/Mid/High (for example Medicine Mid 14 and High 31 citations/year, Geology Mid 4 and High 7). The target was 4,000 papers (about 500 per field). — [§4.1.1](https://arxiv.org/html/2511.16198v1)
- Citation selection was done by LLMs. Stage 1 keeps contexts with a single reference that are real in-text citation sentences. Stage 2 has an LLM pick "the top 5 citations per paper" with specific, numerical or factual claims. Papers with fewer than 3 citations are dropped. A six-class citation function (from Jurgens et al.) and a numeric flag were also assigned by an LLM. — [§4.1.2, §4.1.3](https://arxiv.org/html/2511.16198v1)
- Final size: 1,111 citations for each task. 90:10 stratified split, giving a test set of 112. — [§4.3, §4.5.1](https://arxiv.org/html/2511.16198v1)
- Ground truth: "Ground truth annotations were generated using GPT-4.1 (gpt-4.1-2025-04-14)". The limitation: "The evaluation framework relies exclusively on OpenAI GPT-4.1 ground truth annotations... Future work should incorporate human expert annotations and inter-annotator agreement studies". — [§4.2, §5.2](https://arxiv.org/html/2511.16198v1)
- Contradiction: the HF dataset card calls the data "citation-reference pairs with expert annotations", while the paper says the labels came from GPT-4.1. — [HF dataset card](https://huggingface.co/datasets/sebsigma/SemanticCite-Dataset); [§4.2](https://arxiv.org/html/2511.16198v1)
- **[my analysis]** Label distribution in the released 1,111 items: PARTIALLY_SUPPORTED 476 (42.8%), SUPPORTED 305 (27.5%), UNSUPPORTED 296 (26.6%), UNCERTAIN 34 (3.1%). Citation function: BACKGROUND 564, METHOD 257, RESULT_COMPARISON 241, MOTIVATION 21, EXTENSION 17, FUTURE_WORK 11. Numerical: 299 true (27%). — [HF dataset](https://huggingface.co/datasets/sebsigma/SemanticCite-Dataset)
- Metrics: standard accuracy, macro and weighted F1, "Cohen's κ" (listed in §4.4 but **not reported** in any table), weighted accuracy and ordinal MAE (MAE also not reported). The ordinal mapping is SUPPORTED=3, PARTIALLY=2, UNSUPPORTED=1, UNCERTAIN=0, with penalty |v(i)−v(j)| and ACC_w = 1 − ΣW·CM / (N·3). Text quality is measured by character-set Jaccard and word-length difference. — [§4.4](https://arxiv.org/html/2511.16198v1)
- Results (Table 2), standard accuracy / weighted accuracy / macro-F1 / weighted-F1: Qwen3-1.7B 50.00 / 75.15 / 33.50 / 46.61; Qwen3-4B 66.36 / 83.64 / 49.15 / 65.31; Qwen3-8B 66.07 / 83.93 / 50.13 / 65.73. Reasoning character similarity is 88.07 / 90.01 / 89.33. — [Table 2](https://arxiv.org/html/2511.16198v1)
- Baselines: only a qualitative statement that "all base Qwen3 models demonstrated substantially lower accuracy ... and consistently failed to conform to required JSON output structures". No numbers are given. There is no comparison against GPT-4.1 or any other commercial model apart from the GPT-4.1 labels themselves, no external dataset (SciFact and others are mentioned only in related work), and no ablations of retrieval, reranking, cleaning or metadata. — [§4.5.5](https://arxiv.org/html/2511.16198v1)
- Cost and latency are not in the paper. The README gives "5-15 seconds per citation" for cloud models and "10-30 seconds" for local Ollama models, without a measurement protocol. — [README](https://github.com/sebhaan/semanticcite)

### Inferences
- **[my analysis]** Majority baseline: always predicting PARTIALLY_SUPPORTED scores about 42.8% standard accuracy, so the 1.7B model (50.0%) is only about 7 points above it. Its *weighted accuracy* is 1 − (305·1 + 296·1 + 34·2)/(1111·3) = **79.9%**. That beats the 1.7B model (75.15%) and is within 4 points of the 4B/8B models (83.6–83.9%). This assumes the stratified test set mirrors the full label distribution. Weighted accuracy, the headline metric in the abstract and conclusion ("83.64% weighted accuracy"), is therefore inflated by the label structure.
- **[inference]** With about 3–4 UNCERTAIN items in a 112-item stratified test set, per-class F1 for UNCERTAIN is meaningless and macro-F1 swings a lot. No confidence intervals are given, and the 4B-versus-8B difference (66.36 vs 66.07) is under one test item.
- **[inference]** "Comparable to large commercial systems" (abstract) is really "about 66% agreement with GPT-4.1's labels". The teacher's own accuracy against humans is unknown, so student accuracy is undefined.
- **[inference]** Possible leakage: the LLM chose up to 5 citations per citing paper, and the split was stratified by label. Nothing says citations from the same citing paper or the same reference were kept together. Near-duplicate contexts could then appear in both train and test.
- **[inference]** Selection bias: an LLM picked citations that "warranted verification", and multi-reference contexts were excluded. The test distribution is therefore cleaner than real manuscripts, where most citations are BACKGROUND and are often grouped.

### Gaps
- Attrition from the target of 4,000 papers to 1,111 citations is not reported (download failures, extraction failures, how many references had full text versus abstract only).
- Cohen's κ and ordinal MAE are announced but never reported.

## Pitfalls relevant to a reliability-focused verifier

### Takeaway
The main weaknesses for our purpose are these. (a) "Evidence not retrieved" is labelled UNSUPPORTED. (b) System failures become the verdict UNCERTAIN. (c) The ordinal metric treats UNSUPPORTED and UNCERTAIN as near neighbours and so rewards confusing them. (d) There is no per-stage evaluation, so we cannot tell whether retrieval limits accuracy. (e) All labels come from an LLM and agreement with that LLM is reported as accuracy. (f) The released code differs from the paper on the evaluated configuration (top-k, temperature).

### Cited Findings
- **Absence in 3 snippets is labelled UNSUPPORTED.** The prompt defines UNSUPPORTED as "Not found in source" ([citecheck.py](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)), but the model only sees 3 of the paper's chunks (§3.3). **[my analysis]** In the released data, 255 of 296 UNSUPPORTED reasonings use absence language ("does not mention", "no evidence", "not found" and so on), and only 8 use contradiction language. 251 are absence-only. That is about 85% of UNSUPPORTED labels resting on "the snippets don't say it" (crude regex, an approximate count). — [HF dataset](https://huggingface.co/datasets/sebsigma/SemanticCite-Dataset)
- **The same situation gets inconsistent labels.** **[my analysis]** One UNCERTAIN item's reasoning is "the provided reference text snippets do not mention abduction, modes of inference..." That is the same absence pattern that elsewhere produced UNSUPPORTED, which suggests label noise along exactly the axis that matters to us. — [HF dataset](https://huggingface.co/datasets/sebsigma/SemanticCite-Dataset)
- **The ordinal scale puts UNCERTAIN below UNSUPPORTED** (UNCERTAIN=0, UNSUPPORTED=1). The UNSUPPORTED↔UNCERTAIN confusion therefore costs 1, the minimum penalty. — [§4.4](https://arxiv.org/html/2511.16198v1)
- **Failures become verdicts.** An LLM or parse error returns UNCERTAIN with confidence 0.0. Dense, BM25 and reranker failures are logged and skipped. A PDF that fails to open returns `None`. — [citecheck.py](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- **Unavailable full text.** The author: "the framework implements fallback mechanisms to use reference abstracts when full texts are unavailable ... This limitation represents the primary impediment to achieving higher accuracy rates" (§5.2). No such fallback is in the released `citecheck.py`, and the output records no field for full text versus abstract. — [§5.2](https://arxiv.org/html/2511.16198v1); [citecheck.py](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- **No existence or identity check.** The reference document is supplied by the user. The paper only notes that other tools check "authority databases (Web of Science, PubMed, CrossRef)" (§1.1) and does not do this itself. **[my analysis/inference]** Dataset example: a claim about "over 81,000 drug overdose deaths ... in the 12 months preceding May 2020" is labelled UNSUPPORTED because "the reference document only provides data up to 2015". That looks like a wrong or mismatched reference document, labelled as a content error. — [§1.1](https://arxiv.org/html/2511.16198v1); [HF dataset](https://huggingface.co/datasets/sebsigma/SemanticCite-Dataset)
- **Confidence is not calibrated.** §5.1 claims "confidence calibration and uncertainty quantification", but no calibration metric (ECE, reliability diagram) is reported. **[my analysis]** In the data, confidence is almost a function of the label: SUPPORTED 0.95–1.0 (mean 0.994), UNSUPPORTED mean 0.965, PARTIALLY 0.5–0.95 (mean 0.758), UNCERTAIN 0.0–0.5 (mean 0.356). — [§5.1](https://arxiv.org/html/2511.16198v1); [HF dataset](https://huggingface.co/datasets/sebsigma/SemanticCite-Dataset)
- **Mismatch between paper and code.** Top-3 (paper) versus a 0.95 threshold with max 5 (code). Zero temperature (paper) versus a default of 0.7 (code). An evidence-only instruction (paper) that is missing from the prompt (code). — [§3.1, §3.3, §3.4](https://arxiv.org/html/2511.16198v1); [citecheck.py](https://github.com/sebhaan/semanticcite/blob/main/src/citecheck.py)
- **No per-stage evaluation.** Retrieval, reranking and cleaning get no recall or quality metric tied to the final verdict (§4). A later benchmark paper says this kind of annotation is needed "to separate retrieval failure from evidence interpretation". — [§4](https://arxiv.org/html/2511.16198v1); [arXiv 2612.14537](https://arxiv.org/html/2612.14537)
- **Single teacher model.** All labels come from GPT-4.1, and the author acknowledges "systematic biases inherent in commercial language models" (§5.2). — [§5.2](https://arxiv.org/html/2511.16198v1)
- **Multi-citation and grouped citations** are out of scope: excluded from the data, and per-reference only in the framework (§4.1.3, §5.2). — [arXiv HTML](https://arxiv.org/html/2511.16198v1)

### Inferences
- **[inference]** For our rule that `could_not_verify` must never collapse into `not_found`/unsupported, SemanticCite is a counter-example on three levels. In labels, absence in the top-k becomes UNSUPPORTED. In code, failures become UNCERTAIN. In metrics, the UNSUPPORTED/UNCERTAIN confusion gets the smallest penalty. A verifier built on this design should (1) keep "evidence not retrieved" separate from "evidence contradicts" and from "source unavailable", (2) record whether full text or only the abstract was used, and (3) let errors propagate instead of turning them into labels.
- **[inference]** Retrieval recall puts a ceiling on accuracy that the paper never measures. If the supporting passage is not in the top-3, the best the model can do is UNCERTAIN, and in practice it says UNSUPPORTED. Any re-implementation should log the candidate and reranked lists (the code already does this via `save_retrieval_chunks`) and measure hit rate against gold evidence.
- **[inference]** Reproducibility is weak. The labels come from a closed model snapshot. The data-generation code is not released. The default inference uses temperature 0.7 and cloud models that can change.

### Gaps
- I could not check whether the abstract fallback was used when building the dataset. The dataset has no field for it.

## Author-stated limitations and future work

### Takeaway
The author acknowledges: labels from GPT-4.1 only, English and open-access only, the 2019–2023 time window, per-reference handling of multi-citations, full-text availability (called the "primary impediment"), text-only processing, and scalability. Future work: human annotation with agreement studies, multi-reference evidence synthesis, multilingual and multimodal support, and AI-assisted rewrite suggestions.

### Cited Findings
- GPT-4.1-only ground truth, with a call for "human expert annotations and inter-annotator agreement studies". — [§5.2](https://arxiv.org/html/2511.16198v1)
- "limited to English-language publications and open-access materials", and the 2019–2023 time window. — [§5.2](https://arxiv.org/html/2511.16198v1)
- Multi-reference citations can be classified PARTIALLY SUPPORTED even when the combined evidence would fully support the claim. Future work: "evidence synthesis algorithms". — [§5.2](https://arxiv.org/html/2511.16198v1)
- Paywalls and the abstract fallback are the "primary impediment to achieving higher accuracy rates". — [§5.2](https://arxiv.org/html/2511.16198v1)
- Figures, tables and math are not handled. Deployment scalability is an open issue. Future AI-assisted suggestions to turn PARTIALLY into SUPPORTED. — [§5.2, §6](https://arxiv.org/html/2511.16198v1)

### Inferences
- **[inference]** Not acknowledged: the weakness of the character-similarity metric, the majority-baseline problem in weighted accuracy, the missing retrieval evaluation, the differences between paper and code, and the error-to-UNCERTAIN fallback.

### Gaps
- None.

## Later work citing or critiquing it

### Takeaway
Semantic Scholar shows 12 citing works (as of Dec 2026). Most cite it as related work. Two critique it in substance: a claim-normalization paper argues that raw-claim retrieval of this kind is flawed and that its LLM-generated labels are a dataset limitation, and a RAG/agentic benchmark notes that it uses a single retrieval pass. Others position it as working on isolated citation–reference pairs with no manuscript-level ingestion.

### Cited Findings
- Semantic Scholar: citationCount 12. Citing works include "Beyond Hallucinated References" (arXiv 2612.14537), RefVerifier (arXiv 2609.07652, ATIQSER '26), "Understanding before verifying: Claim normalization..." (arXiv 2608.30145), Evidence-Ledger Adjudication (arXiv 2607.26512), sciwrite-lint (arXiv 2604.08501), "Detecting and Correcting Reference Hallucinations..." (arXiv 2604.03173), and a Scientific Reports paper on LLM citation-quality scoring (10.1038/s41598-026-60947-3). — [Semantic Scholar API](https://api.semanticscholar.org/graph/v1/paper/arXiv:2511.16198)
- He et al. (CNCV): "When such a claim is used as a retrieval query (Haan, 2025), these characteristics give rise to scope mismatch, perspective mismatch, and proposition entanglement". Their own 1,444-instance human-annotated dataset "addresses a limitation of existing resources, which rely on ... LLM-generated annotations (Haan, 2025)". They report about +10–12% macro-F1 from claim normalization. — [arXiv 2608.30145](https://arxiv.org/abs/2608.30145)
- "Beyond Hallucinated References": "Their pipeline performs a single retrieval pass rather than iterative tool use". They suggest SemanticCite's evidence snippets could support oracle-evidence experiments. — [arXiv 2612.14537](https://arxiv.org/html/2612.14537)
- RefVerifier: SemanticCite "evaluate[s] isolated, manually supplied claims rather than parsing complete manuscripts". — [arXiv 2609.07652](https://arxiv.org/html/2609.07652)
- sciwrite-lint: it "operates on individual citation–reference pairs and provides no manuscript-level ingestion". It cites SemanticCite as showing that QLoRA Qwen3-4B "achieves strong results". — [arXiv 2604.08501](https://arxiv.org/html/2604.08501)

### Inferences
- **[inference]** None of the citing works re-evaluates SemanticCite's released models on human-labelled data. Its accuracy against humans remains unknown.

### Gaps
- I did not check Google Scholar, which may list more citing works. Five of the 12 citing papers were checked for mentions; the rest were not read.
