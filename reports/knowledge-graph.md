# Research gaps in “knowledge graph”

Built 2026-12-11 from 2,400 papers (2015–2026, the 200 most cited per year in OpenAlex): 8,622 concepts, 9,204 authors, 56,858 studied-together concept pairs.

## Verified gaps

Each pair is linked by many bridge concepts in the graph but almost never studied together. *Global* counts are papers in all of OpenAlex whose title or abstract mentions the concept.

| # | Status | Concept A | Concept C | Bridges | Global A | Global C | Global both |
|---|---|---|---|---|---|---|---|
| 1 | open gap | link prediction | retrieval-augmented generation | 47 | 11,877 | 29,521 | 34 |
| 2 | open gap | graph convolutional networks | retrieval-augmented generation | 40 | 25,680 | 29,521 | 20 |
| 3 | open gap | graph neural networks | LLM agents | 31 | 61,855 | 12,275 | 34 |
| 4 | open gap | hallucination mitigation | knowledge graph completion | 36 | 821 | 2,224 | 0 |
| 5 | open gap | large language models | recurrent neural networks | 32 | 267,544 | 78,461 | 387 |
| 6 | open gap | hallucination mitigation | link prediction | 32 | 821 | 11,877 | 1 |
| 7 | open gap | large language models | linked data | 29 | 267,544 | 24,809 | 98 |
| 8 | open gap | graph convolutional networks | hallucination mitigation | 25 | 25,680 | 821 | 0 |
| 9 | under-explored | anomaly detection | large language models | 39 | 100,806 | 267,544 | 1,848 |
| 10 | under-explored | knowledge graph completion | retrieval-augmented generation | 51 | 2,224 | 29,521 | 14 |

## Top gap: link prediction × retrieval-augmented generation

11,877 papers mention *link prediction* and 29,521 mention *retrieval-augmented generation*, but only **34** mention both. Interactive view: [`knowledge-graph-top-gap.html`](knowledge-graph-top-gap.html)

Bridges (A – B – C), with the most cited paper behind each hop:

- **knowledge graphs**: 27 papers with A, 47 with C
  - 2018 · [Modeling Relational Data with Graph Convolutional Networks](https://doi.org/10.1007/978-3-319-93417-4_38)
  - 2024 · [HippoRAG: Neurobiologically Inspired Long-Term Memory for Large Language Models](https://doi.org/10.52202/079017-1902)
- **large language models**: 4 papers with A, 81 with C
  - 2024 · [LLMs for knowledge graph construction and reasoning: recent capabilities and future opportunities](https://doi.org/10.1007/s11280-024-01297-w)
  - 2024 · [From Local to Global: A Graph RAG Approach to Query-Focused Summarization](https://doi.org/10.48550/arxiv.2404.16130)
- **graph neural networks**: 9 papers with A, 7 with C
  - 2018 · [Modeling Relational Data with Graph Convolutional Networks](https://doi.org/10.1007/978-3-319-93417-4_38)
  - 2024 · [G-Retriever: Retrieval-Augmented Generation for Textual Graph Understanding and Question Answering](https://doi.org/10.52202/079017-4224)
- **knowledge graph embedding**: 50 papers with A, 1 with C
  - 2015 · [Learning Entity and Relation Embeddings for Knowledge Graph Completion](https://doi.org/10.1609/aaai.v29i1.9491)
  - 2024 · [RAG-based explainable prediction of road users behaviors for automated driving using knowledge graphs and large language models](https://doi.org/10.1016/j.eswa.2024.125914)
- **question answering**: 2 papers with A, 12 with C
  - 2024 · [LLMs for knowledge graph construction and reasoning: recent capabilities and future opportunities](https://doi.org/10.1007/s11280-024-01297-w)
  - 2024 · [Performance comparison of retrieval-augmented generation and fine-tuned large language models for construction safety management knowledge retrieval](https://doi.org/10.1016/j.autcon.2024.105846)

Who could close it:

- Experts on A: Quan Wang, Jens Lehmann, Jian Tang
- Experts on C: Costas Mavromatis, Yu Su, Yiheng Shu
- Shortest co-author chain: Jens Lehmann → Volker Tresp → Zhen Han → Costas Mavromatis

## Momentum

| Concept | Papers | In last 3 years | Since |
|---|---|---|---|
| LLM agents | 26 | 100% | 2024 |
| GraphRAG | 11 | 100% | 2024 |
| graph-based retrieval-augmented generation | 11 | 100% | 2024 |
| graph foundation models | 9 | 100% | 2024 |
| multimodal large language models | 9 | 100% | 2024 |
| hallucination mitigation | 51 | 98% | 2021 |
| retrieval-augmented generation | 107 | 97% | 2021 |
| hallucinations | 12 | 92% | 2023 |

## Backtest: would NextEdge have seen it coming?

Graph rebuilt from papers up to the cutoff; precision@20 = share of the top 20 predicted gaps that were first studied together after the cutoff.

| Cutoff | NextEdge | Popularity baseline | Random |
|---|---|---|---|
| 2019 | 45% | 45% | 7.7% |
| 2020 | 60% | 35% | 5.4% |
| 2021 | 55% | 35% | 4.5% |
| 2022 | 40% | 30% | 3.1% |
