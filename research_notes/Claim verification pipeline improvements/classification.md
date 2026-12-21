# Claim verification: the final classification step (supports / contradicts / not addressed)

Scope: recent (2025–2026) work on the step that decides whether retrieved evidence supports a citing claim, compared with the "LLM classification" step of SemanticCite (arXiv 2511.16198). Research budget: about 15 tool calls. Most numbers below come from abstracts or HTML pages read through a summarising fetch tool. Treat them as provisional until checked in the PDFs.

## Baseline: what SemanticCite (2511.16198) does at the classification step

### Takeaway
SemanticCite gives a fine-tuned small Qwen3 the top 3 reranked 512-character chunks and asks for a 4-way ordinal label plus JSON reasoning and a self-reported confidence. Its ground truth is GPT-4.1 labels, it reports no confusion matrix, and the best macro-F1 is only about 50%.

### Cited Findings
- Paper: "Citation Verification with AI-Powered Full-Text Analysis and Evidence-Based Reasoning" (SemanticCite), Sebastian Haan, Univ. of Sydney, 20 Nov 2025 — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)
- Labels: SUPPORTED (3), PARTIALLY SUPPORTED (2), UNSUPPORTED (1), UNCERTAIN (0). They are treated as ordinal, and UNCERTAIN is the only abstention-like option — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)
- Models: Qwen3 1.7B, 4B and 8B, QLoRA fine-tuned (4-bit, r=16, alpha=32) with Alpaca-style templates. Commercial or local LLMs can also be called via LangChain/LiteLLM. **GPT-4.1 produced the ground-truth labels** used for both training and evaluation — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)
- Input: hybrid retrieval (15 dense + 15 BM25 chunks), then the FlashRank reranker, then the **top 3 passages** go to the classifier. Chunks are 512 characters with a 50-character overlap. The prompt says to judge only on the text, not on general knowledge. The paper does not say whether it uses zero-shot, few-shot or chain-of-thought prompting — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)
- Output: JSON with the label, reasoning (summary plus point-by-point analysis), a confidence from 0 to 1, and ranked evidence snippets with their locations. No calibration or threshold procedure is described. The confidence bands are simply tied to the labels — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)
- Results on 112 test examples:

  | Model | Accuracy | Macro-F1 | Weighted-F1 |
  |---|---|---|---|
  | Qwen3 1.7B | 50.0% | 33.5% | 46.6% |
  | Qwen3 4B | 66.4% | 49.2% | 65.3% |
  | Qwen3 8B | 66.1% | 50.1% | 65.7% |

  No per-label metrics or confusion matrix are given — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)
- Stated failure modes:
  - Most errors fall into the neighbouring class.
  - Multi-reference claims are judged one source at a time, so a claim can be "partially supported" even when the sources together support it fully.
  - Falling back to the abstract when the full text is missing is the main limit on accuracy.
  - The labels come from a single model, so they may carry its bias.

  — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)

### Inferences
- The "weighted accuracy" (about 84%) gives partial credit for near misses, which hides a macro-F1 of about 50%. Any improved verifier should report macro-F1, per-label metrics and a confusion matrix.
- UNCERTAIN mixes two different situations: "evidence was ambiguous" and "the full text could not be read". DIAOS's rule (`could_not_verify` never collapses into `not_found`) needs these kept apart. Access failure should be decided by the pipeline, not chosen by the LLM.
- Training and evaluating on GPT-4.1 labels measures agreement with GPT-4.1, not with humans. DIAOS needs a human-labelled gold set.

### Gaps
- Per-label errors of SemanticCite and its comparison against commercial LLMs were not reported, so I could not find them.

## Recent citation-faithfulness benchmarks: accuracy and failure points

### Takeaway
Frontier LLMs reliably catch gross errors (no evidence, wrong paper, about 93–100%). They fail on subtle mismatches: partial evidence, over- or under-generalisation, wrong page or passage within the right paper, swapped entities, and approximate numbers. The main failure is accepting a citation because it is *on topic*, not because it supports the specific claim.

### Cited Findings
- **"How Are Citations Wrong?"** (Liu, Zhou, Portet, Labbé; arXiv Nov 2026):
  - Data: 1,453 manually annotated citations, with 8 error categories plus "Other" plus "Correct". Eight LLMs are evaluated in thinking and non-thinking modes — [arXiv 2611.38957](https://arxiv.org/abs/2611.38957)
  - Best 10-way scores: macro-F1 60.1 (Qwen-3.5 397B, thinking) and micro-F1 80.0. Reduced to binary correct/incorrect, scores are near ceiling (about 96.7 macro-F1) — [arXiv HTML 2611.38957](https://arxiv.org/html/2611.38957)
  - Per-category F1 with thinking: No Evidence 0.92–0.99, Correct 0.78–0.86, Numeric 0.73–0.87, Opposite 0.62–0.75, Entity 0.39–0.55, Over-Generalization 0.28–0.53, Over-Specific 0.17–0.52, Partial Evidence 0.19–0.43 — [arXiv HTML 2611.38957](https://arxiv.org/html/2611.38957)
  - Failure modes:
    - Models silently "auto-correct" tortured phrases or entity errors before judging.
    - They dismiss anomalies as typos.
    - They show approximation bias (accepting 300 where the source says 278).
    - They split on strict versus implicit entailment.

    — [arXiv HTML 2611.38957](https://arxiv.org/html/2611.38957)
- **"Is this Citation on Point?"** (Verma; legal domain; ICML 2026 AI-for-Law workshop):
  - Catch rates: wrong-case corruptions are caught 93–100% of the time, but wrong-pinpoint corruptions only 37–61% (court opinions) and 52–83% (briefs) — [arXiv 2608.12571](https://arxiv.org/abs/2608.12571)
  - GPT-5.4 at high reasoning effort still misses 40% of pinpoint errors on opinions. Bigger models and more reasoning narrow the gap but do not close it — [arXiv 2608.12571](https://arxiv.org/abs/2608.12571)
  - Asking the model to verify support *at the cited location* raises recall but also false positives. Models accept on topical relatedness — [arXiv 2608.12571](https://arxiv.org/abs/2608.12571)
- **SourceCheckup** (Wu, Zou et al., Nature Communications Apr 2025; preprint Feb 2024): an automated source-verification judge.
  - It had 88% agreement with a consensus of three physicians — [arXiv 2402.02008 / PMC](https://pmc.ncbi.nlm.nih.gov/articles/PMC12003634/)
  - 50–90% of responses from seven LLMs were not fully supported by their cited sources. About 30% of statements from GPT-4o with web search were unsupported — [PMC12003634](https://pmc.ncbi.nlm.nih.gov/articles/PMC12003634/)
- **Hybrid retrieval + NLI + open LLMs** for scientific claim verification (arXiv Nov 2026), on 2,035 claims from SciFact plus CliniFact:
  - Llama 3.1 8B: accuracy 0.811, macro-F1 0.720.
  - DeBERTa-v3 NLI: accuracy 0.374. It is fine on SciFact but collapses on CliniFact.
  - Llama beats Qwen3 on accuracy but loses on macro-F1. Accuracy alone misleads.

  — [arXiv 2611.03093](https://arxiv.org/html/2611.03093) (from search snippet, not verified in full text)
- **SciFact gold-label audit** (BioNLP 2026): it finds non-trivial label errors in SciFact train and dev. Recasting mislabelled evidence as NEI changes 3-way results. Some disagreements are "debatable but defensible" — [ACL Anthology 2026.bionlp-1.9](https://aclanthology.org/2026.bionlp-1.9.pdf)
- **SciFact-Open** (2022, older): 279 claims against 500K abstracts. Model performance drops substantially in the open setting — [arXiv 2210.13777](https://arxiv.org/pdf/2210.13777)
- **CiteGuard** (Oct 2025): LLM judges often *reject correct* citations for lack of domain knowledge, with recall as low as 16–17%. The retrieval-augmented version reaches 68.1% on CiteME, against 69.2% for humans — [arXiv 2510.17853](https://arxiv.org/html/2510.17853) (search snippet)
- **CITECHECK** (Feb 2025, Chinese): GPT-4o was best zero-shot. Fine-tuned 7–8B models were also strong — [arXiv 2502.10881](https://arxiv.org/pdf/2502.10881) (search snippet)
- **Mental-health LLM literature reviews** (2026): of 333 citation-claims, only 43.5% were "completely accurate" against their cited source — [Springer, Journal of Technology in Behavioral Science](https://link.springer.com/article/10.1007/s41347-026-00630-6) (search snippet)
- **Existence-only benchmarks** (fabricated references, not claim support): CiteAudit uses a multi-agent pipeline with metadata extraction, retrieval and judgment, but its abstract has no numbers — [arXiv 2602.23452](https://arxiv.org/abs/2602.23452). HALLMARK has 2,526 BibTeX entries across 14 hallucination types — [arXiv 2607.18360](https://arxiv.org/abs/2607.18360). GhostCite finds 1.07% of papers contain invalid or fabricated citations — [arXiv 2602.06718](https://arxiv.org/html/2602.06718v1)

### Inferences
- For DIAOS, "no evidence" and "contradicted" are the easy cases. "Partially supported" and "overstated" (over-generalisation) are where LLMs fail and where most real miscitations are. The confusion matrix will probably concentrate errors there.
- Topical relevance is the main false-accept driver. The retrieved passage must be checked for the *specific* proposition, not the topic.
- Two errors pull in opposite directions, so both precision and recall per label are needed: false accepts from topical similarity (legal pinpoint, approximation bias) and false rejects from missing domain knowledge (CiteGuard).

### Gaps
- I did not obtain numbers for ClaimCheck, CliniFact alone, SciClaimHunt LLM baselines, CiteME 2025 updates, or OpenScholar/ScholarQA citation evaluation within the budget.

## Label design and annotation agreement

### Takeaway
Fine labels (partial, over-generalised, entity or numeric error) are useful for diagnosis, but humans agree on them only "substantially" (κ about 0.63–0.76), and models score lowest on exactly those labels. Binary or 3-way labels are near ceiling for frontier models. The practical design is a small primary label set plus an optional error-type tag.

### Cited Findings
- Inter-annotator agreement on the 10-way scientific citation-error taxonomy: Cohen's κ = 0.763 on the SciCiteVal-derived portion (15 samples) and 0.634 on the Qasper-derived portion (49 samples). The agreement samples are small — [arXiv HTML 2611.38957](https://arxiv.org/html/2611.38957)
- Partial Evidence had only 25 samples and "Other" 18. "Other" scored F1 of about 0 because the label is rare and ill-defined — [arXiv HTML 2611.38957](https://arxiv.org/html/2611.38957)
- Collapsing 10-way to binary gives about 96.7 macro-F1 and too little spread to tell models apart — [arXiv HTML 2611.38957](https://arxiv.org/html/2611.38957)
- In legal citation work, binary NLI framing (supports / does not support) is called too coarse for real citation support — [arXiv 2608.12571](https://arxiv.org/abs/2608.12571)
- SemanticCite's 4 ordinal labels give about 66% accuracy and about 50% macro-F1, with most errors between neighbouring labels — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)
- In SciFact, many disagreements involve the NEI boundary. Sending disagreements to "Not Enough Evidence" moves SciFact accuracy by 17–19 points, but CliniFact by only 1–3 — [arXiv 2611.03093](https://arxiv.org/html/2611.03093); [BioNLP 2026 audit](https://aclanthology.org/2026.bionlp-1.9.pdf)
- SourceCheckup's automated judge vs physician consensus: 88% agreement — [PMC12003634](https://pmc.ncbi.nlm.nih.gov/articles/PMC12003634/)

### Inferences
- Suggested DIAOS label set:
  - **Primary verdict**: `supported`, `partially_supported`, `not_supported` (the evidence does not address the claim), `contradicted`.
  - **Pipeline-level states** decided by code, never by the LLM: `could_not_verify` (the source could not be accessed or parsed) and `reference_not_found` (existence check failed).
  - **Optional error tag**: overstated, numeric, entity, misattributed.
- Agreement is shakiest at the partial/supported and not-addressed/contradicted boundaries. Measure the team's own κ on a sample before trusting any accuracy number on those labels.

### Gaps
- I found no published κ specifically for the supports/partial/unsupported labels of scientific in-text citations beyond the small samples above.

## Small specialised verifiers vs big LLMs

### Takeaway
On LLM-AggreFact (grounded fact-checking across 11 datasets), small specialised checkers are close to frontier LLMs: FactCG-DeBERTa-L (0.4B) scores 75.6 and MiniCheck-Flan-T5-L (0.8B) 75.0, against GPT-4o at 75.9 and Claude-3.5 Sonnet at 77.2. The 2025–2026 top (about 79.5) is held by 9–27B specialised grounding models. Reasoning LLMs are not listed.

### Cited Findings
- LLM-AggreFact leaderboard, current snapshot:

  | Rank | Model | Size | Score |
  |---|---|---|---|
  | 1 | GauntletScore | – | 79.5 |
  | 3 | nimble-v4-max | 27B | 79.5 |
  | 4 | Decido-1 Grounding | – | 79.2 |
  | 5 | Clef | 27B | 79.0 |
  | 6 | Decider v1.2 | 27B | 78.7 |
  | 10 | nimble-v4 | 9B | 77.8 |
  | 11 | Bespoke-MiniCheck-7B | 7B | 77.4 |
  | 12 | Claude-3.5 Sonnet | – | 77.2 |
  | 15 | Granite Guardian 3.3 | 8B | 76.5 |
  | 16 | Mistral-Large 2 | 123B | 76.5 |
  | 17 | GPT-4o-2024-05-13 | – | 75.9 |
  | 18 | FactCG-DeBERTa-L | 0.4B | 75.6 |
  | 19 | Qwen2.5-72B | 72B | 75.6 |
  | 20 | MiniCheck-Flan-T5-L | 0.8B | 75.0 |

  QwQ-32B-Preview scores 71.8. o1, o3, R1 and Claude extended thinking are not listed, nor are AlignScore or HHEM. No update date is shown — [LLM-AggreFact leaderboard](https://llm-aggrefact.github.io/)
- Bespoke-MiniCheck-7B was trained on synthetic data from Llama-3.1-405B — [search result summary of Bespoke docs](https://docs.bespokelabs.ai/models/bespoke-minicheck)
- GauntletScore (2026) reports about 79.55 with an "auditable" fact-checking design and an open-weight variant — [arXiv 2612.01008](https://arxiv.org/pdf/2612.01008); [arXiv 2611.22027](https://arxiv.org/pdf/2611.22027) (not read in full)
- "Verify with Caution" (Jan 2025) warns against relying on imperfect factuality metrics — [arXiv 2501.14883](https://arxiv.org/pdf/2501.14883) (title only, not read)
- On scientific claims, a generic DeBERTa-v3 NLI model reached only 0.374 accuracy on SciFact plus CliniFact, against 0.81 for Llama 3.1 8B. Generic NLI transfers badly to clinical text — [arXiv 2611.03093](https://arxiv.org/html/2611.03093)
- Fine-tuned 7–8B models are competitive with GPT-4o on Chinese citation faithfulness — [arXiv 2502.10881](https://arxiv.org/pdf/2502.10881)

### Inferences
- MiniCheck- or FactCG-class models output a calibrated-looking support probability, are cheap and deterministic, and are binary (supported vs not). They suit a **second, independent check**: a cross-check on the LLM's `supported` verdicts, or a triage pass. They do not fit as the only classifier for a 4-way label, because they cannot say "contradicted" or "partial".
- LLM-AggreFact is mostly summarisation and RAG grounding, not scientific citations, so leaderboard ranks may not transfer. Validate on a DIAOS gold set.

### Gaps
- I did not find LLM-AggreFact scores for AlignScore, HHEM-2.1, LettuceDetect, ModernBERT-NLI or reasoning models in this pass. Scores of AlignScore and HHEM are known from older (2023–2024) papers, but I did not source them here.

## Reasoning models for verification

### Takeaway
Thinking mode clearly helps on fine-grained, semantic error types (+13 macro-F1 on a 10-way citation taxonomy) and barely on binary decisions (+1.4, sometimes negative). It is not uniform across models: one Claude model got worse with thinking. Reasoning does not fix topical-acceptance errors (GPT-5.4 at high effort still misses 40% of pinpoint errors).

### Cited Findings
- Thinking vs no-thinking:
  - 10-way task, seven models with both modes: +6.5 micro-F1 and +13.0 macro-F1 on average.
  - Binary reduction: only +1.4 macro-F1, and two models get worse.
  - Biggest gains are on Over-Generalization and Over-Specific.
  - Claude-Sonnet-5.5 was worse with thinking (47.3 vs 49.0 macro-F1, confirmed by a rerun).

  — [arXiv HTML 2611.38957](https://arxiv.org/html/2611.38957)
- Extended reasoning narrows but does not close the wrong-pinpoint gap in legal citation checking — [arXiv 2608.12571](https://arxiv.org/abs/2608.12571)
- DeepSeek-R1 overthinks on simple questions and keeps re-verifying after reaching the correct answer — [DeepSeek-R1 paper](https://arxiv.org/pdf/2501.12948); ["Thoughtology"](https://arxiv.org/pdf/2504.07128)
- In numerical claim verification (EMNLP 2025 Findings), "reasoning drift" is observed, and a trained verifier for test-time scaling beat DeepSeek-R1 by 27.44% (snippet was garbled, so verify) — [ACL Anthology 2025.findings-emnlp.1322](https://aclanthology.org/2025.findings-emnlp.1322.pdf); see also [arXiv 2509.22101 "Think Right, Not More"](https://arxiv.org/pdf/2509.22101)

### Inferences
- Use reasoning mode only if DIAOS keeps fine labels (partial/overstated). For a binary or 3-way verdict, the cost probably does not pay off. Measure on the gold set per model, because the effect varies by model.

### Gaps
- I found no direct 2025–2026 study of *sycophancy toward the citing claim* in citation verification. The closest evidence is "auto-correction" and "approximation bias" (the model charitably reinterprets the claim) — [arXiv HTML 2611.38957](https://arxiv.org/html/2611.38957)

## Calibration, abstention, ensembles, judge biases

### Takeaway
Current best practice for LLM judges is selective evaluation: estimate confidence, abstain or escalate below a threshold tuned on a small labelled calibration set, and optionally retrieve more evidence before abstaining. Self-reported 0–1 confidence (as in SemanticCite) is not a calibrated confidence.

### Cited Findings
- **"Trust or Escalate"** (ICLR 2025):
  - Cascaded Selective Evaluation: the judge abstains or escalates when confidence is low.
  - The threshold comes from a user-set risk tolerance and is tuned on a small calibration set.
  - "Simulated Annotators" estimates the chance that humans would agree, and improves calibration without extra supervision.

  — [ICLR 2025 paper](https://proceedings.iclr.cc/paper_files/paper/2025/file/08dabd5345b37fffcbe335bd578b15a0-Paper-Conference.pdf)
- **"Judge, Retrieve, or Abstain"**: for factual web verification, the judge retrieves more evidence when uncertain and abstains only if uncertainty remains, with stated risk guarantees — [ResearchGate](https://www.researchgate.net/publication/412589027_Judge_Retrieve_or_Abstain_Uncertainty-Guarded_LLM_Judging_with_Provable_Risk_Guarantees) (not read in full)
- Linear probes on judge hidden states can estimate reliability, but they need labelled verdicts and internal activations, so they do not work with API models — [arXiv 2512.22245](https://arxiv.org/pdf/2512.22245)
- Judges under-use the non-directional (neutral or abstain) verdicts their instructions allow ("Cherry-pick Override") — [arXiv 2606.07834](https://arxiv.org/pdf/2606.07834) (title and snippet only)
- HALLMARK:
  - It recommends the **false positive rate** as the deployment metric, because it sets the human review workload.
  - Agentic lookups raise recall but inflate the FPR.
  - Verifier rankings change with the definition of "hallucination".
  - Every flag still needs human review.

  — [arXiv 2607.18360](https://arxiv.org/abs/2607.18360)

### Inferences
- For DIAOS, there are two distinct kinds of "uncertain":
  1. **Pipeline facts**: no full text, source API failed, parse failed. These produce `could_not_verify`, are set by code before the LLM is called, and the LLM never sees them.
  2. **Judgment uncertainty**: the evidence was read but is ambiguous. This can be `uncertain` or `abstain`, chosen by a threshold on agreement across k samples or judges, and recorded as such.
- Cheap confidence for API models: sample the verdict k times (self-consistency) or use 2 different judges (for example the LLM plus MiniCheck). Disagreement leads to abstention. Tune the threshold on the gold set to a target error rate.

### Gaps
- I found no 2025–2026 citation-specific study of self-consistency or multi-judge ensembles with numbers. I did not research position or verbosity bias in single-item verification (they are mostly studied for pairwise judging).

## Requiring evidence: quoted spans and verbatim checks

### Takeaway
Forcing the model to quote the supporting span, then checking in code that the quote exists verbatim (after normalisation) in the source, is cheap and directly attacks the main failure: accepting on topical similarity. Work from 2025–2026 shows that models accept citations even when the quoted language is absent.

### Cited Findings
- GPT-5 accepted a citation and claimed support even when the quoted language was missing from the cited page. The paper tested a prompt that makes the model check whether the quoted language appears in the target text before accepting — [arXiv 2608.12571](https://arxiv.org/pdf/2608.12571) (via search snippet)
- A legal hallucination-detection benchmark has "verbatim misquote" as an explicit error category and requires quotations and holdings to be confirmed against the original — [arXiv 2606.21155](https://arxiv.org/pdf/2606.21155) (snippet)
- R2LM 2025 workshop paper, 500 claim–quote pairs (news, legal, science, literature):
  - A hybrid pipeline checks whether the quoted span is present and faithful to its source, and reaches 96.4% accuracy.
  - GPT-4 and Claude 3 miss up to 37% of misattributions under the stricter regime.

  — [R2LM 2025 proceedings](https://acl-bg.org/proceedings/2025/R2LM%202025/pdf/2025.r2lm-1.1.pdf) (snippet, unverified)
- Models "auto-correct" errors (tortured phrases, entity swaps) before judging, so they miss mismatches that a literal comparison would catch — [arXiv HTML 2611.38957](https://arxiv.org/html/2611.38957)
- SemanticCite returns ranked evidence snippets with source locations, but does not report checking that the model's cited text exists in the source — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)

### Inferences
- A concrete DIAOS rule:
  1. The LLM must return `evidence_quote` (exact sentences from the passage) with every `supported`, `partially_supported` or `contradicted` verdict.
  2. Code then checks the quote against the retrieved text, using normalised whitespace, hyphenation and Unicode, plus a fuzzy threshold for PDF extraction noise.
  3. If no valid quote is found, the verdict is downgraded to `not_supported` or flagged for review, and the overrule is recorded.

  This fits "no verdict without evidence".
- Numeric and entity checks can be deterministic too: extract the numbers and named entities in the claim and look for them in the quote. This addresses the approximation-bias and entity-error failures.

### Gaps
- I found no study quantifying how often LLM-produced quotes are fabricated in scientific citation verification specifically.

## Evaluation practice

### Takeaway
Report per-label precision, recall and F1, macro-F1 and a confusion matrix against a human-labelled gold set with measured inter-annotator κ. Do not rely on accuracy or "weighted accuracy". Report the false-positive rate on `supported` (silent false accepts) and on flags (review workload) separately.

### Cited Findings
- Accuracy and macro-F1 rank models differently: Llama 3.1 beats Qwen3 on accuracy (0.811 vs 0.808) but loses on macro-F1 — [arXiv 2611.03093](https://arxiv.org/html/2611.03093)
- SemanticCite's weighted accuracy (about 84%) against a macro-F1 of about 50% shows how partial credit hides errors — [arXiv 2511.16198](https://arxiv.org/html/2511.16198)
- A binary view near ceiling (about 97 F1) cannot tell models apart. The 10-way view can — [arXiv HTML 2611.38957](https://arxiv.org/html/2611.38957)
- FPR is the deployment metric. Rankings depend on how the labels are defined, so release per-type labels and allow re-scoring — [arXiv 2607.18360](https://arxiv.org/abs/2607.18360)
- Human baselines:
  - SourceCheckup judge vs physicians: 88% agreement — [PMC12003634](https://pmc.ncbi.nlm.nih.gov/articles/PMC12003634/)
  - CiteME human baseline: 69.2% — [arXiv 2510.17853](https://arxiv.org/html/2510.17853)
  - Citation-error taxonomy: κ of 0.63–0.76 — [arXiv HTML 2611.38957](https://arxiv.org/html/2611.38957)
- Benchmark gold labels themselves contain errors (SciFact audit), so check disagreements by hand before counting them as model errors — [BioNLP 2026](https://aclanthology.org/2026.bionlp-1.9.pdf)

### Inferences
- DIAOS evaluation table per run:
  - a confusion matrix over the primary labels, plus `could_not_verify`;
  - per-label precision, recall and F1, and macro-F1;
  - the false-accept rate (gold not-supported, predicted supported);
  - the abstention rate and accuracy on non-abstained items;
  - the `could_not_verify` rate under injected faults (it must not leak into `not_supported`);
  - κ between Elif and Dellwyn on a shared sample.

### Gaps
- Small gold sets (SemanticCite n=112; taxonomy κ on n=15/49) give wide confidence intervals. I found no guidance on the minimum gold-set size for this task.
