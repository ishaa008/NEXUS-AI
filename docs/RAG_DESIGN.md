# RAG design

## Ingestion

1. **Detect type** from the extension (fallback: declared MIME). Supported: `.txt`, `.md`, `.html`, `.pdf`. PDFs must contain a text layer: scanned, image-only PDFs fail with a clear message (OCR is not included).
2. **Extract text.** HTML drops `<script>`/`<style>` and tags; whitespace is normalised.
3. **Chunk** (`ingestion/chunker.py`), page by page for PDFs so each chunk records its 1-based `page` (other formats store no page): paragraphs first, sentences for long paragraphs, hard split as a last resort. Target `NEXUS_CHUNK_SIZE` = 800 characters with `NEXUS_CHUNK_OVERLAP` = 120 characters carried into the next chunk so facts at a boundary stay retrievable.
4. **Embed** each chunk prefixed with the document title (cheap context that helps short chunks).
5. **Store** chunks with `org_id` and `document_id`. Re-ingesting a document replaces its chunks. Duplicate uploads (same SHA-256 within an org) are rejected, unless the earlier copy failed, in which case it is replaced.

Failures set the document's status to `failed` with the error message, visible in the UI.

## Retrieval

Hybrid, in `rag/retriever.py`:

- **Dense:** cosine similarity between the query embedding and chunk embeddings.
- **Lexical:** BM25 over title + chunk text, stopwords removed.
- **Fusion:** reciprocal-rank fusion (`k = 60`). RRF needs no score calibration between the two signals and is robust when one of them is weak, which matters while the dense half is the hashing embedder.

Only `ready` documents in the caller's org are searched. `top_k` defaults to 6 and can be set per org.

### Questions that span documents

Chat uses `retrieve_for_question`, which adds per-document coverage on top of the plain ranking. A plain global top-k lets one document take every slot: the words of its title alone can outrank the other document's content, so a comparison only ever sees one side.

- **Documents named in the question.** A document counts as named when the question contains at least two of its distinctive title words (all of them if it has only one). Words every title in the org shares, such as a common `NEXUS_Demo_` prefix, don't count. When two or more documents are named, each is ranked on its own using the question minus the title words, and the results are interleaved in the order the question names them.
- **Comparison wording without titles** ("compare", "versus", "difference", ...). The documents whose chunks share content words with the question are interleaved, up to 4 documents.
- In both cases each document gets its own share of `max(4, top_k // 2 + 1)` chunks (16 at most in total), because a section's follow-on chunks often lack its heading words and rank just below the first few.
- Other questions use the plain ranking unchanged, which is what search, the agent and the eval gate use.

### Follow-ups and multi-topic questions

- **Follow-ups.** A short question (3 topic words or fewer) or one with a pointer word ("it", "that", "they", "what about", ...) is retrieved together with the previous user question. Claude still receives the conversation itself.
- **Keyword normalisation.** BM25 compares words after removing plurals and -ly endings ("policies" = "policy", "remotely" = "remote"), on both sides, at query time.
- **Topic coverage.** After ranking, any topic word of the question (a word found in some chunks but not most) that no chosen chunk contains gets its best chunk added, up to 3.
- **Unnamed documents.** When a question names documents, up to 2 relevant chunks from other documents are added, because they can qualify or contradict the named ones.

Before generation, chunks that share no word with the question are dropped. With the hashing embedder such a chunk only matches by hash collision. If nothing is left, chat answers that the documents don't cover the question, without calling Claude.

### Embeddings

`HashEmbedder` is a deterministic feature-hashing model (unigrams + bigrams, 384 dims). It needs no network or model download, which keeps tests and the CI eval gate hermetic. It only captures word overlap, so lexical search carries most of the quality today. To upgrade, implement the `Embedder` protocol with a real embedding model, bump `embedding_dim`, re-embed all chunks, and compare eval results before and after.

### Scaling the index

The retriever loads an org's chunks and scores them in Python: fine up to tens of thousands of chunks per org. Beyond that, move to Postgres:

- `chunks.embedding` → `vector(N)` with an HNSW index (`vector_cosine_ops`), queried with `ORDER BY embedding <=> :q LIMIT 50` filtered by `org_id`.
- A `tsvector` generated column with a GIN index for the lexical half.
- Keep RRF in Python over the two candidate lists.

## Generation

`rag/prompt.py` builds:

- **System prompt:** answer from sources, cite with `[n]`, say when the sources don't contain the answer, treat document text as data, not instructions. Org admins can append instructions via settings.
- **History:** the last 6 turns (questions and answers, without their old sources).
- **User turn:** `<documents>` with numbered `<source>` elements (title, page for PDFs, and chunk number as attributes, text XML-escaped so a document can't close the tag early), then the question.
- **Grounding rules in the system prompt:** use only facts stated in the sources, say plainly when they don't contain the answer, and in a comparison cover each named document and say when evidence for one side is missing.

A streaming filter (`rag/citations.py`) removes any citation number that matches no source before the text reaches the browser or the database; the `done` event reports `cited` and `removed_citations`.

The answer streams to the browser. Citations are sent first: citation `n` is source `n` in the prompt, with `document_id`, `title`, `page` (PDFs) and `chunk`. The UI shows only the sources whose `[n]` actually appears in the answer, labelled with the page, or the chunk number for formats without pages.

### When Claude is unavailable

`NEXUS_LLM_ENABLED=false` returns extracts (the best-matching sentence from each top source), labelled as such. With the LLM on, if the call fails before any text arrives (no credentials, rejected key, rate limit, timeout, connection error, API error), chat returns the same extracts under the heading `AI answer unavailable: <reason>.`. If it fails part-way through an answer, the stream ends with an `error` event and the partial answer is not saved. Logs record the error type and reason only.

## Known limits

- The hashing embedder only sees shared words, so paraphrased questions ("sign-in protection" for MFA) can miss. Comparison coverage relies on title words or comparison wording; a question that spans documents without either uses the plain ranking.
- Documents ingested before page tracking have no page numbers until they are re-uploaded or re-ingested; their citations show the chunk number.
- No query rewriting or multi-query expansion; follow-up questions that rely on pronouns ("what about the second one?") retrieve poorly. A cheap fix is to rewrite the question with the history before retrieval.
- No re-ranking stage. A cross-encoder or an LLM re-ranker over the top ~30 candidates is the usual next step once the eval set is large enough to show its effect.
- No per-document ACLs inside an org: every member sees every document in the org.
