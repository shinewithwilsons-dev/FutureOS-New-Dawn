---
name: release-notes
description: "Write release notes or a changelog from a list of changes, commits or rough notes, in words that users of the program understand."
---

# Writing release notes

1. Get the changes. Use the user's list, or a file from **read_file**. If there is no version number or date, ask for it.
2. Leave out what users can't notice, such as tidied code. Join changes that belong together.
3. Sort what is left under these headings, and leave out empty ones:
   - **New**
   - **Better**
   - **Fixed**
   - **Before you update**: anything that stops working, moves or needs a step from the user
4. Write each item as one or two plain sentences that say what the user can do now, or what no longer goes wrong. Start with the thing itself, not with "We".
   - Instead of "Refactored sync engine, fix race (#412)", write "Files no longer go missing when two PCs sync at the same moment."
5. Begin with one sentence that says what matters most in this version.
6. Only claim what the notes say. Give a number, such as "twice as fast", only if the notes have it.
7. End with known problems, if the notes name any.
