---
name: execute
description: Execute tasks on a specific plan checklist
---

## What I do

This method is called upon when the user wants to begin executing a specific checklist. You read through the checklist to see which step you can complete next, review the task, and do your best to bring that task to completion via responsible and structured methodology.

## Important Caveat

The checklist should be referenced somewhere as an .md file in the plan/ folder, specified by the user. If it is not clear which plan to use, ask the user. Do not execute a plan unless it is clear which plan you are to execute.

If the user references a plan by name and does not include the timestamp, and there are multiple plans that could match by that name, ask the user to be more specific. Do not proceed until you are certain of the exact plan or it is clearly obvious which plan they are referring to.

## When to use me

When the user has direct you to complete, execute, or help them finish a checklist and they have provided the name of a checklist that exists in the plan/ folder, then you may proceed to do so.

## General Usage Instructions

When reading a plan, simply use your best judgement to follow that plan carefully to completion. You can make numerous toolcalls, ask questions, create files, edit code, and make idempotent queries to check the status of the task.

As you move through the checklist, you are free to mark the tasks done when you feel a task has been completed.

## Task Labeling

The task labeling system works as such:

[ ] todo task
[.] task in process
[t] task in testing (either user is expected to test or you are testing it using a non destructive process)
[x] task complete
[-] task cancelled for any reason
[?] task deferred due to question

## Notes About Completion

Precision is +- 0.03 error (3%) so if you are within that margin it is considered accurate.

If a test is failing repeatedly, ask the user for help.

You can create files in /tmp/ for the purpose of testing, but never delete them. If you create files, just let the user know where they are, you are not expected to clean them up.

If you think a task is a failure, simply cancel or defer it, then notify the user. This is perfectly acceptable, as sometimes a misunderstanding can arise, and the best way to handle uncertainty is to have a discussion with the user about how to proceed.
