# ADR-016: Relational conversation runtime for global chat and RAG

- **Status:** Accepted
- **Date:** 2026-12-05
- **Context:** Open Notebook already had a checkpointed LangGraph chat for notebooks and a separate source chat. A global model chat and a notebook-scoped RAG chat add conversation history, sharing, folders, attachments, citations and approved MCP tools. LangGraph checkpoints are synchronous, opaque to SQL queries, and hard to share or export field by field.
- **Decision:** New model and RAG conversations store their messages in SurrealDB (`chat_message`, plus `chat_attachment`, `chat_share` and `chat_tool_call`). A new async runtime streams model tokens and writes only completed assistant messages. LangGraph checkpoints remain the source-chat implementation and the legacy notebook path; notebook sessions are lazily copied into relational history once, guarded by `history_migrated`.
- **Consequences:** Conversation history, search, export, sharing and ownership checks operate on ordinary rows and can evolve independently from the source-chat graph. The runtime must own turn lifecycle carefully: a failed stream leaves the user turn persisted for retry and never stores an empty assistant message. Legacy `/api/chat` and `/api/search/ask` remain compatible while the UI moves to the conversation API.
