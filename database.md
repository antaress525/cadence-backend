# Schéma de base de données

```text
┌──────────────────────────────────────────────────────────────┐
│                       GenerationBatch                        │
├──────────────────────────────────────────────────────────────┤
│ - id: BigInteger (PK)                                        │
│ - file_name: String(255)                                     │
│ - prompt_template: LongText                                  │
│ - total_rows: UnsignedInteger                                │
│ - completed_count: UnsignedInteger                           │
│ - failed_count: UnsignedInteger                              │
│ - status: Enum('PENDING', 'PROCESSING', 'COMPLETED', 'FAILED')│
│ - created_at: Timestamp                                      │
│ - updated_at: Timestamp                                      │
│ - finished_at: Timestamp (nullable)                          │
└──────────────────────────────┬───────────────────────────────┘
                               │ 1
                               │
                               │ 1..*
┌──────────────────────────────┴───────────────────────────────┐
│                         ArticleTask                          │
├──────────────────────────────────────────────────────────────┤
│ - id: BigInteger (PK)                                        │
│ - generation_batch_id: BigInteger (FK)                       │
│ - row_index: UnsignedInteger                                 │
│ - theme: String(500)                                         │
│ - status: Enum('QUEUED', 'RUNNING', 'SUCCESS', 'ERROR')      │
│ - error_message: String(1000) (nullable)                     │
│ - created_at: Timestamp                                      │
│ - updated_at: Timestamp                                      │
└──────────────────────────────┬───────────────────────────────┘
                               │ 1
                               │
                               │ 0..1
┌──────────────────────────────┴───────────────────────────────┐
│                       ArticleResponse                        │
├──────────────────────────────────────────────────────────────┤
│ - id: BigInteger (PK)                                        │
│ - article_task_id: BigInteger (FK, UNIQUE)                   │
│ - content: LongText                                          │
│ - created_at: Timestamp                                      │
└──────────────────────────────────────────────────────────────┘
```
