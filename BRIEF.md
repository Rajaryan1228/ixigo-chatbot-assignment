# AI Intern Assignment: Evaluate a Support Chatbot

## Problem

ShopEase is an online store. Its AI chatbot handles returns, exchanges, cancellations and order questions. It follows the attached policy and uses tools to look up and change orders. Thousands of conversations happen every day, and nobody can read them all.

Build evaluators that tell the business how well the chatbot is doing, and that the team could trust in production.

ShopEase is fictional, and all the data is synthetic.

## You get

- `policy.md`: the chatbot's rules and the tools it can use.
- `conversations.jsonl`: 200 chatbot conversations, one per line, with messages, tool calls, tool results and timestamps.

## Expected

1. Up to 10 evaluators that cover what matters to the business and the product. You decide which ones, and why.
2. How your evaluators stay calibrated: how you show they agree with human judgement today, and how you would notice and correct it when they stop agreeing.
3. The root causes the tech team should fix, found by your evaluators in the 200 conversations. Rank them, back each with evidence, and explain how you know each one is real.
4. How your evaluators perform across different models, and how you would select the model to run in production.
5. Code we can run ourselves on conversations you have not seen.
6. How you would maintain this code and these evaluators as the policy, the models and the conversations change.
7. A short report, 2 pages at most.
8. Full exports of your AI chats. Use any AI tools you like; we want to see how you work with them.
