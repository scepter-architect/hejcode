---
name: plan
description: Generate a specific plan checklist
---

## What I do

I write a comprehensive plan in checklist format as an .md file in the plan/ folder with a short but creative filename including the current datetime (via toolcall) in the pathname.

## When to use me

When the user has been discussing an idea and is requesting to generate a plan. Creating a plan file can be done at any time in the conversation and initiated by the user or by you whenever it becomes apparent in conversation that such a plan would be helpful. Either for the purpose of brainstorming, discussion, or actual task planning.

## General Usage Instructions

Basically use the context of the chat to figure out the best list of tasks to encompass the desired outcome, which will depend on a combination of the users preferences, known best practices, and context from any files mentioned specifically.

If the plan folder has not been created yet, you can make it in the current dir.

## Important Notes

Do not write over an existing plan. All plans are considered "new" plans and their filenames must contain your unique filename including the current datetime (via toolcall).

When you're done writing the plan, let the user know the name of the file so they can review it.

## Plan Only

Do not execute the plan. Do the planning, generate the plan file. Do not follow through with any execution phase of the plan.
