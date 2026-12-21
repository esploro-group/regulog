---
name: regulation-retriever
description: Find the financial regulations that apply to an investment scenario by semantic search over the indexed rule base, returning regulation text, IDs and relevance scores. Use when the regulog agent needs to know which rules apply to a client's request (product, amount, retail or professional) before generating a proof.
---

# regulation-retriever

Retrieve relevant financial regulations for a given investment scenario using semantic search.

## Description

Accepts `product`, `amount`, and `client_type`, then uses `ZVectorSearchTool` to find the top 5 most relevant regulations from the indexed rule base. Returns regulation text, IDs, and relevance scores.

## Invocation

The agent invokes this skill when it needs to understand what regulations apply to a client's investment request.

### Example queries

- "What regulations apply to a retail client investing £50k in cryptocurrency?"
- "Find rules about suitability assessments for high-risk products."

## Parameters

| Name | Type | Required | Description |
|------|------|----------|-------------|
| product | str | yes | Investment product (e.g., crypto, equity_fund, bond) |
| amount | int | yes | Investment amount in GBP |
| client_type | str | yes | "retail" or "professional" |

## Returns

```json
{
  "regulations": [
    {
      "id": "COBS_9_2_1R",
      "title": "Suitability: Personal recommendation",
      "text": "A firm must take reasonable steps...",
      "relevance_score": 0.92
    }
  ]
}
```

## Tools used

- `ZVectorSearchTool`
