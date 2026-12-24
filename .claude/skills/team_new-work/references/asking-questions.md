# Asking the developer (all team_* skills)

The one definition of how a question is asked and closed. It applies to every question of `team_new-work`, `team_what-to-build`, `team_start-build` and `team_resume-work`, approvals included. Where a step says "a round of 1 to 4 questions", it means which questions belong together, **not** one dialog with four questions in it.

## One question at a time

1. **One question per `AskUserQuestion` call.** Never put two in one dialog: the dialog moves the developer to the next question before you can react to what they wrote in the first.
2. **Every dialog has the option `Ask something first`** (last; description: "I have a question before I answer"). The dialog takes at most four options, so offer at most three others ("You decide" counts as one). "Other" is added by the app: do not add it.
3. Say how many are left in the question text when there are several (`Question 2 of 4: ...`).
4. **Free-text questions are asked in chat,** not in a dialog. An intake list may be one chat message; the developer may answer some and ask about others.

## When the developer asks back

It is a question back when they pick `Ask something first`, or when their text (in "Other", in a note, or in chat) asks something, doubts the question, or says they do not understand it. A text that both answers and asks counts as a question back. **It is never an answer, and never permission to go on.**

1. **Stop.** No next question, no dialog, no subagent, no edit, no phase change. The current question stays open.
2. `Ask something first` with no text: reply "What would you like to know?" and end your turn.
3. **Answer it in chat**, in full, reading the code or docs first when the answer is there. If you do not know, say so.
4. **End your turn** with the open question repeated in one plain line (`Still open: <question>`). No dialog here: the developer must be able to type freely.
5. They ask again: answer again, as many times as it takes. There is no limit, and it does not count toward the round limit.
6. **The question closes only when they give an answer.** "OK", "thanks" or "got it" after an explanation is not one, unless it clearly accepts an option you just recommended. If unsure, ask "Shall I take that as <option>?".
7. Then say what you recorded in one line (`Recorded: <answer>`), and only then ask the next question. If the talk changed the question or its options, ask the changed one; if it made later questions pointless, drop them and say so.

An approval ("Approve this split?", "Is this exactly what to build?") works the same way: a question about the plan is not a yes.

## When an answer does not fit

Text in "Other" that is neither an option nor a question is an answer in the developer's own words: record it as written. If it is unclear, ask about **that** answer before anything else. A dismissed dialog is no answer: ask in chat what they would like to do; never take the recommended option for them.
