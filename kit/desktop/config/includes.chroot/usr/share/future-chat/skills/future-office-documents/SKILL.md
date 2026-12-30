---
name: future-office-documents
description: "Make a letter, report, form, invoice, budget or other document for Future Office: a .mydoc for Future Write, a .mysheet for Future Sheets, or a PDF."
---

# Making Future Office documents

1. Choose the kind from what the user wants to do with it:
   - words, to edit later: `.mydoc` with **make_document**
   - words, to print or send: `.pdf` with **make_document**
   - numbers, lists or sums: `.mysheet` with **make_sheet**
2. If something important is missing, such as a name, a date or an amount, ask one short question. Don't invent it. For small gaps, leave a clear blank like `[your address]`.
3. Write the whole content first, then call the tool once.
4. Afterwards, say in one or two sentences what is in the file and which blanks to fill in. Offer to open it with **open_file**.

## Documents

- Give the text as Markdown. Use one `#` title, `##` for sections, and tables where they help.
- A letter has: the sender's address, the date, the recipient, a greeting, the reason in the first sentence, the details, what should happen next, and a closing.
- A report starts with the answer. Put the reasons after it.

## Spreadsheets

- The first row holds headings.
- Give numbers as numbers, without a currency sign or thousands separator.
- Give sums as formulas, so they stay right when the user changes something: `=SUM(B2:B9)`, `=B2*C2`. Row 1 is the headings, so the first data row is 2.
- Check each formula's cell names against the rows before you call the tool.
