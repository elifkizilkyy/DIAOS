# Citation Verifier Flow

Planned flow of the citation verifier, with the owner of each part and the failure scenarios
each step must handle. Purple: Elif, blue: Dellwyn, yellow: shared. Design rationale and rules
are in [architecture.md](architecture.md#citation-verifier); scenario definitions are in
[requirements.md](requirements.md#35-failure-scenarios).

```mermaid
flowchart TD
    REQ["Client request<br/>list of papers (1..N)<br/><b>Owner: shared</b>"] --> FAN

    subgraph BATCH["VerificationBatchWorkflow · Owner: Elif"]
        FAN["Start one child workflow per paper<br/>bounded concurrency<br/><b>Owner: Elif</b><br/>⚠ S1 worker crash mid-batch<br/>⚠ S8 overload in parallel runs"]
        AGG["Collect per-paper reports and failures<br/><b>Owner: Elif</b><br/>⚠ S1 worker crash mid-batch"]
    end

    FAN --> P1
    R --> AGG
    AGG --> OUT["Result shown in client<br/><b>Owner: Dellwyn</b>"]

    subgraph PAPER["PaperVerificationWorkflow (one per paper) · Owner: shared · ⚠ S1 crash at any step"]
        P1["fetch_paper<br/>open access or hand-downloaded test-set file<br/>validate the PDF<br/><b>Owner: Elif</b><br/>⚠ S2 API error / timeout<br/>⚠ S6 corrupted or placeholder PDF"]
        P2["Step 1: extract_references<br/>references + citing sentences<br/><b>Owner: Dellwyn</b><br/>⚠ S3 references missed or merged<br/>⚠ S4 malformed LLM output"]
        LOOP{{"For each reference<br/><b>Owner: shared</b>"}}
        P1 --> P2 --> LOOP

        subgraph EX["Step 2a: Does the cited paper exist?"]
            L["lookup_arxiv · lookup_openalex<br/>lookup_crossref · lookup_dblp<br/>shared cache + per-source rate limit<br/><b>Owner: Elif</b><br/>⚠ S2 API error / timeout / rate limit<br/>⚠ S3 partial or empty results<br/>⚠ S7 all sources down<br/>⚠ S8 one slow source blocks others<br/>⚠ S9 failed lookup cached and reused"]
            M["Deterministic match<br/>DOI / arXiv ID, else title + authors + year<br/><b>Owner: Dellwyn</b><br/>⚠ S5 model claims a match that is wrong"]
            V{"Existence verdict<br/><b>Owner: Dellwyn</b><br/>⚠ S3 empty result taken as not_found<br/>⚠ S7 sources down taken as not_found"}
            L --> M --> V
        end

        subgraph CS["Step 2b: Does the cited paper support the sentence?"]
            T["get_full_text<br/>open access or local file, else abstract only<br/><b>Owner: Dellwyn</b><br/>⚠ S6 corrupted or placeholder text"]
            J["judge_claim (LLM)<br/>schema-validated, passage as evidence<br/><b>Owner: Dellwyn</b><br/>⚠ S4 malformed LLM output<br/>⚠ S5 model claims support that isn't there"]
            CV{"supported / not_supported / cannot_tell<br/><b>Owner: Dellwyn</b>"}
            T --> J --> CV
        end

        LOOP --> L
        V -- verified --> T
        V -- "metadata_mismatch / not_found / could_not_verify" --> SKIP["Claim support skipped"]
        CV --> R["build_report (after all references)<br/>both verdicts + source record + passage<br/><b>Owner: Dellwyn</b>"]
        SKIP --> R
    end

    subgraph LEGEND["Failure scenarios"]
        LG["S1 worker crash mid-run<br/>S2 API errors, timeouts, rate limits<br/>S3 partial or empty source results<br/>S4 malformed LLM output<br/>S5 model wrongly reports a match or claim support<br/>S6 placeholder or corrupted data<br/>S7 all sources unavailable<br/>S8 overload in parallel runs<br/>S9 failed or partial lookup cached and reused"]
    end

    classDef elif fill:#e9d8fd,stroke:#6b46c1,color:#1a1a1a
    classDef dellwyn fill:#d6e9ff,stroke:#2b6cb0,color:#1a1a1a
    classDef shared fill:#fff3c4,stroke:#b7791f,color:#1a1a1a
    classDef legend fill:#f5f5f5,stroke:#999,color:#1a1a1a
    class FAN,AGG,P1,L elif
    class P2,M,V,T,J,CV,R,OUT dellwyn
    class REQ,LOOP,SKIP shared
    class LG legend
```