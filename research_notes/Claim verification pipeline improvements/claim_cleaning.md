# Turning a citing sentence into a verifiable claim: cleaning, decontextualization, extraction, decomposition

Scope note: about 15 tool calls. Items marked **(older)** are pre-2024. Items marked **(from memory, not fetched)** are well-known papers whose details I did not re-check in this session; check them before quoting numbers.

## What the baseline (arXiv 2511.16198, SemanticCite) cleaning step actually does

### Takeaway
SemanticCite's "preprocessing" is a light, single-reference rewrite. It removes citation markers and author attributions and turns "X et al. found Y" into a fact-centred statement of Y, while keeping numbers. It is trained on GPT-4.1 outputs, evaluated only against those outputs (by character similarity), never checked for meaning drift, and multi-citation sentences are excluded from its training data.

### Cited Findings
- Paper: *SemanticCite: Citation Verification with AI-Powered Full-Text Analysis and Evidence-Based Reasoning*, Sebastian Haan (Univ. of Sydney), arXiv 2511.16198, 20 Nov 2025. The pipeline is: preprocessing, then hybrid retrieval (15 dense ChromaDB + 15 BM25 chunks of 512 chars with 50 overlap, from PyMuPDF), then FlashRank reranking to the top 3, then an LLM that outputs label, confidence, evidence and reasoning — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)
- Preprocessing "transforms raw citations into standardised claims by removing reference markers, author attributions, and publication identifiers". It keeps numerical values and factual assertions and turns author-centred statements into fact-centred ones (e.g. passive form) — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)
- The exact prompt is not quoted in the HTML paper; it is only described as instructing GPT-4.1 to remove markers, convert to fact-centred form, keep numbers and make the claim stand alone — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)
- Model: the "ground truth" rewrites come from GPT-4.1 (gpt-4.1-2025-04-14). Fine-tuned rewriters are Qwen3 1.7B/4B/8B (QLoRA, 1,111 examples) — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)
- Evaluation: character similarity to the GPT-4.1 rewrite (93.3% / 94.2% / 94.3%), 100% valid outputs, length difference +0.1 to +0.4 words. No ablation of the step and no meaning-fidelity check. The authors themselves flag that GPT-4.1 ground truth may introduce systematic bias, and propose human annotation as future work — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)
- Multi-citation: contexts with more than one reference are filtered out of training data (Sec. 4.1.3). Multi-reference citations are verified one source at a time (Sec. 5.2), with no described way to decide which part of the sentence belongs to which reference — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)
- The paper does not describe how citing sentences are extracted from citing papers (no Grobid mention) — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)
- A secondary search summary says SemanticCite looks at "both the immediate sentence and the broader paragraph" during classification. I could not confirm this in the fetched text, so treat it as unconfirmed — [arXiv 2511.16198 PDF](https://arxiv.org/pdf/2511.16198)

### Inferences
- The step's weak points are: (1) it is measured by surface similarity to another LLM, so a fluent rewrite that changes the meaning (drops "may", merges two findings, swaps the subject) would score high; (2) there is no rule for multi-citation sentences; (3) there is no "this citation is not checkable" outcome; (4) the original sentence is not kept as part of the verdict's evidence.
- A cheap, defensible improvement is to keep the cleaning step but wrap it: keep the original text next to the cleaned claim, run a two-way entailment back-check (original ⇔ cleaned), and treat a failed check as "rewrite rejected, use the original with markers stripped deterministically", not as a silent pass.

### Gaps
- The exact SemanticCite preprocessing prompt (may be in their repo or appendix; not checked).

## Decontextualization, molecular facts, Claimify, atomic decomposition, and "decomposition dilemmas"

### Takeaway
The 2024–2025 work agrees on two points. First, claims should be made **minimally** self-contained, not maximally rewritten (molecular facts). Second, an explicit "is there anything verifiable here / is it ambiguous?" gate before extraction matters more than the decomposition itself (Claimify's ablation). Splitting into atomic facts is not a free win: with strong verifiers it can hurt accuracy (Decomposition Dilemmas, NAACL 2025).

### Cited Findings
- **Claimify** (Metropolitansky & Larson, Microsoft Research; ACL 2025, arXiv 2502.10855). It has three LLM stages, each given a configurable window of preceding and following sentences — [arXiv 2502.10855v2](https://arxiv.org/html/2502.10855v2)
  - *Selection*: label the sentence "No verifiable claims" (dropped), rewrite it to keep only the verifiable parts, or keep it as is.
  - *Disambiguation*: detect referential ambiguity ("they", "next year") and structural ambiguity, including whether a clause is a factual claim or the author's interpretation. If readers would not agree on one reading, the sentence is labelled "Cannot be disambiguated" and dropped.
  - *Decomposition*: produce decontextualized claims. Information inferred from context rather than stated in the sentence is put **in brackets** so it is marked as less reliable.
  - Results with gpt-4o: entailment of claims by source 99.0% (VeriScore 99.2%, SAFE 96.6%, DnD 89.1%); element-level coverage macro-F1 83.7% vs 62.5% VeriScore, 57.3% SAFE, 56.2% DnD; decontextualization "desirable" 80.6% vs about 78–79% for baselines (not significant vs VeriScore with Bing).
  - Ablation: removing Selection dropped element-level F1 to 54.4%, the largest drop.
  - Entailment checking: an off-the-shelf NLI model (Nie et al. 2020) did poorly. An LLM entailment prompt disagreed with the authors' labels in 5/80 claims, vs 32 and 12 for two NLI setups.
  - Decontextualization metric: rather than asking whether a claim "looks" self-contained, check whether adding the missing context **changes the verification verdict**.
- Claimify's stated key feature is to extract claims only when the system is confident about the correct reading of the source — [ACL Anthology 2025.acl-long.348](https://aclanthology.org/2025.acl-long.348); [MSR blog](https://www.microsoft.com/en-us/research/?p=1134179)
- **Molecular facts** (Gunjal & Durrett, Findings of EMNLP 2024, arXiv 2406.20079). Fully atomic facts can lose the context needed to verify them. A "molecular fact" must meet two criteria: *decontextuality* (it stands alone) and *minimality* (as little added information as possible). Molecular facts balance minimality with verification accuracy in ambiguous settings better than prior decontextualization methods — [arXiv 2406.20079](https://arxiv.org/pdf/2406.20079.pdf); [ACL Anthology](https://preview.aclanthology.org/dashboard/2024.findings-emnlp.215)
- **Decomposition Dilemmas** (Hu, Long & Wang, NAACL 2025, arXiv 2411.02400). In Decompose-Then-Verify, decomposition helps weaker verifiers on simpler sub-claims. For stronger verifiers, the accuracy gain may not offset the extra noise. ChatGPT improved with claim-level decomposition while **GPT-4 got worse**. Error types include over-fragmenting simple facts and, when the focus is on verifiability, dropping essential details — [ACL Anthology 2025.naacl-long.320](https://aclanthology.org/2025.naacl-long.320); [arXiv 2411.02400v2](https://arxiv.org/html/2411.02400v2)
- An AACL 2026 long paper cites the "decomposition dilemma" as its motivation. I could not extract its text, so its findings are unknown — [2026.aacl-long.184](https://aclanthology.org/2026.aacl-long.184.pdf)
- **(older, from memory, not fetched)** Choi et al. 2021, "Decontextualization: Making Sentences Stand-Alone" (TACL). It defines the task as rewriting a sentence so it is interpretable out of context while keeping its truth conditions, with a "infeasible" label when this cannot be done — [TACL 2021](https://aclanthology.org/2021.tacl-1.27)
- **(older/2024, from memory, not fetched)** FActScore (Min et al., EMNLP 2023) splits text into atomic facts and scores the fraction supported — [arXiv 2305.14251](https://arxiv.org/abs/2305.14251). VeriScore (Song et al., 2024) extracts only *verifiable* claims, using surrounding context — [arXiv 2406.19276](https://arxiv.org/abs/2406.19276)

### Inferences
- For a citing sentence, the useful parts of Claimify are its gates, not its decomposition: (a) "is there anything checkable against this reference?", (b) "can the scope be resolved unambiguously?". Both should be explicit outcomes, not silent drops. This fits the project rule that `could_not_verify` must not collapse into `not_found`. "Not checkable" and "ambiguous" need their own labels too.
- Claimify's bracket convention maps well onto the "no silent meaning change" goal. Anything the rewriter adds from the paragraph (resolving "this method" to "BERT") goes in brackets, so a reviewer or a deterministic check can tell stated content from inferred content.
- Given Decomposition Dilemmas, splitting a citing sentence into atomic facts by default is risky with a strong verifier LLM. Most citing sentences are already short. Decompose only when one sentence carries several distinct findings attributed to the same reference, and score the verdict per sub-claim with the original kept.
- Claimify's decontextualization test ("does adding context change the verdict?") is a cheap ablation the lab can run: verify with the cleaned claim and with the raw sentence, and log disagreements as possible rewrite errors.

### Gaps
- No 2025–2026 paper found that applies Claimify, molecular facts or decomposition specifically to **citing sentences** in scholarly papers. Transfer is inferred, not measured.
- Exact context window sizes used by Claimify (in an appendix not read).

## Citation-specific issues: multi-citation sentences, attribution scope, surrounding paragraph, citation intent

### Takeaway
Real citation contexts often span several sentences and several intents (MultiCite). Sentence-only baselines fail when the relevant span is part of a sentence or crosses sentences. No 2025–2026 work I found solves "which clause belongs to which reference" for verification. The evidence points to: use the paragraph as context, resolve the span per reference, and keep the decision visible.

### Cited Findings
- **(older, 2022)** MultiCite (Lauscher et al., NAACL 2022). It has 12,653 citation contexts from about 1,200 computational-linguistics full-text papers, annotated as **multi-sentence, multi-label** contexts. It supports tasks including context identification given a citation and evidence-based assessment of the citing–cited relationship. Its labels follow Jurgens et al.: Background, Motivation, Uses, Extends, Similarities, Differences, Future Work. Data at allenai/multicite — [ACL Anthology 2022.naacl-main.137](https://aclanthology.org/2022.naacl-main.137); [arXiv 2107.00414](https://arxiv.org/abs/2107.00414)
- **(older, 2022)** CORWA defines citation span detection as finding the text whose information comes directly from a specific cited paper. If a paper is only cited and not discussed, the span is just the marker. Spans range from part of a sentence to several consecutive sentences — [arXiv 2205.03512](https://arxiv.org/pdf/2205.03512)
- **(older, 2017)** For Wikipedia citation spans, a citing-sentence-only baseline does well when the span is a full sentence, but "performance of baselines drops drastically" for sub-sentence or multi-sentence spans — [arXiv 1707.07278](https://arxiv.org/pdf/1707.07278)
- **(2026)** A study of attribution granularity finds attribution quality peaks at intermediate, paragraph-level granularity. Sentence-level citations can break the semantic dependencies needed to attribute evidence — [arXiv 2604.01432](https://arxiv.org/html/2604.01432v2)
- **(2026)** When models put several citations at the end of a sentence, the cited segments tend to span the whole sentence, which blurs which part comes from which source — [arXiv 2602.11509](https://arxiv.org/pdf/2602.11509)
- **(2025)** DEER benchmark: an LLM method for finding the evidence behind a claim beat sliding-window baselines (all citations within k = 5/10/15 around the claim) on Jaccard and precision — [arXiv 2512.17776](https://arxiv.org/pdf/2512.17776)
- **(2025)** CC30k (30,734 ML citation contexts) kept only contexts that uniquely identify the cited paper. This is a context-quality filter — [arXiv 2511.07790](https://arxiv.org/pdf/2511.07790)
- **(2026)** DeepSciVerify checks a claim against the cited paper's abstract first and escalates to full-text passages only when that is inconclusive. It reports 86.7 Micro-F1 on the SCitance benchmark (+4.5 over abstract-only) and resolves 67% of cases without full text — [arXiv 2605.27710](https://arxiv.org/abs/2605.27710)
- **(older, from memory, not fetched)** Citation-intent datasets: SciCite (Cohan et al., NAACL 2019; background / method / result comparison) — [arXiv 1904.01608](https://arxiv.org/abs/1904.01608). ACL-ARC (Jurgens et al., TACL 2018). CiteWorth (Wright & Augenstein, 2021; sentence "cite-worthiness") — [arXiv 2105.10912](https://arxiv.org/abs/2105.10912). SciFact (Wadden et al., EMNLP 2020) built its claims by having experts rewrite **citances** into atomic claims, which is a human precedent for this exact step — [arXiv 2004.14974](https://arxiv.org/abs/2004.14974)

### Inferences
- For a sentence like "A [1] and B [2] improve X", per-reference scoping should be an explicit step. Its output is the clause or clauses attributed to each reference, plus a flag when the attribution is ambiguous (e.g. one claim backed by "[1,2,3]" jointly). For a grouped citation, the honest default is to check the full claim against each reference and treat "partially supported" as expected, not as a failure.
- Give the rewriter the paragraph (or ±1–2 sentences) to resolve "this", "they" and "the method". Bracket anything taken from that context, as in Claimify.
- Citation intent helps mainly as a gate. Background, method/tool and survey citations often make no checkable factual claim about the cited paper's results. The SciCite/ACL-ARC label sets are a ready vocabulary.

### Gaps
- No dataset found that annotates **clause-to-reference attribution inside multi-citation sentences for verification** (MultiCite and CORWA annotate spans or intents, not verifiability).
- No direct 2025–2026 comparison of sentence vs paragraph context for citation *verification* accuracy.

## Fidelity risk of LLM rewriting and how to check it

### Takeaway
No paper I found measures how often citing-sentence rewrites drop hedges or change meaning. The best available practice is: keep the original, check entailment in both directions between original and rewrite (an LLM judge did better than off-the-shelf NLI in Claimify), and mark anything inferred from context. Entailment checks do not prove faithfulness on their own.

### Cited Findings
- SemanticCite evaluates its rewrites only by character similarity to GPT-4.1 outputs and notes the risk of systematic bias from LLM ground truth — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)
- Claimify checks that each claim is entailed by its source sentence plus context. The LLM entailment judge disagreed with humans in 5 of 80 cases vs 12–32 for NLI models — [arXiv 2502.10855v2](https://arxiv.org/html/2502.10855v2)
- Decomposition errors include dropping essential details when the focus is on verifiability — [arXiv 2411.02400v2](https://arxiv.org/html/2411.02400v2)
- A support-based (NLI) check can only show that a passage *entails* a claim, not that the claim was *derived* from it. Post-rationalized citations look "correct" but are not "faithful", and support checks score at chance at detecting them — [arXiv 2611.17161](https://arxiv.org/pdf/2611.17161)
- In a related setting (translation to formal logic), passing an entailment check did not guarantee translation faithfulness — [search summary of related 2025–2026 work; primary source not identified, treat as weak]

### Inferences
- Concrete check for the lab: cleaned ⇒ original **and** original ⇒ cleaned (bidirectional entailment, i.e. same meaning), plus deterministic checks that every number, negation ("not", "no", "fails") and hedge ("may", "suggests", "preliminary") in the original is still present. If any check fails, keep the original with markers stripped by regex, and log the event. Never let a failed check pass silently.
- Store the original sentence, the paragraph, the cleaned claim and the check results with every verdict. That meets the project's "every verdict carries its evidence" rule and makes rewrite errors auditable.
- Hedge changes matter for verdicts: "may improve" vs "improves" can flip supported vs overstated. A hedge mismatch should therefore be its own logged failure, not a soft score.

### Gaps
- No empirical rate of hedge loss or meaning drift in LLM rewrites of **citation** sentences was found.
- No validated, off-the-shelf "rewrite fidelity" benchmark for scholarly citing sentences was found.

## Non-checkable citations (surveys, tools, datasets, "see [3]")

### Takeaway
Filter them with an explicit label (e.g. `not_checkable` with a reason) before verification, rather than asking the verifier to classify them. Claimify's ablation shows the verifiability gate is the most valuable stage. No 2025–2026 dataset labels non-checkable citations directly.

### Cited Findings
- Claimify's Selection stage drops sentences with "No verifiable claims". Removing that stage caused the largest quality drop (element F1 83.7% → 54.4%) — [arXiv 2502.10855v2](https://arxiv.org/html/2502.10855v2)
- No dataset found that directly labels non-verifiable citations with citation context. The closest filters are CC30k's "uniquely identifies the cited paper" filter and LongCite-45k's coverage filter (drops answers with fewer than 20% cited statements), which are not verifiability labels — [CC30k arXiv 2511.07790](https://arxiv.org/pdf/2511.07790); [LongCite, ACL Findings 2025](https://aclanthology.org/2025.findings-acl.264.pdf)
- SciCiteVal (LREC 2026; Liu, Zhou, Labbé) labels 1,034 citation–evidence pairs as Correct (302) / Incorrect (302, five subtypes) / Unrelated (430). It is a candidate eval set, though it does not separate "not checkable" — [ACL Anthology 2026.lrec-1.125](https://aclanthology.org/2026.lrec-1.125/)

### Inferences
- A gate with reasons ("pointer/survey", "tool/dataset/software used", "method used, no claim about cited results", "checkable claim") is simple, auditable and testable on a hand-labelled set. Citation-intent labels (SciCite: method vs background vs result) can seed the categories.
- Report `not_checkable` counts in the evaluation, so filtering cannot hide failures (a high `not_checkable` rate is itself a signal). Tool and dataset citations can still get an existence check (does the reference exist?), even without a claim-support check.

### Gaps
- No measured precision of LLM "is this checkable?" gating on scholarly citations was found.

## Grobid / citation-context extraction feeding this step

### Takeaway
Not researched in depth in this session. SemanticCite does not describe citing-side extraction at all, so the citing-sentence boundaries and the marker-to-reference links the cleaning step relies on are an unexamined input in the baseline.

### Cited Findings
- SemanticCite uses PyMuPDF for the *reference* PDFs and does not mention Grobid or how citation contexts are extracted from citing papers — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)
- CC30k and MultiCite both treat context identification (which text belongs to a citation) as a non-trivial task of its own — [arXiv 2511.07790](https://arxiv.org/pdf/2511.07790); [arXiv 2107.00414](https://arxiv.org/abs/2107.00414)

### Inferences
- Since the cleaning step depends on correct marker-to-reference linking, an extraction error (wrong reference linked, sentence split mid-claim) passes straight into a "clean" claim that looks fine. Keep the extractor's marker offsets and paragraph with the claim so these errors can be traced.

### Gaps
- No 2025–2026 evaluation of Grobid citation-context accuracy was retrieved here (the repo's own `improve-extraction` work is the better source).
