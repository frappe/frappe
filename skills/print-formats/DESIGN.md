# Designing a print format

The reader must find three things in five seconds: who sent it, what it is, and the one figure or fact they need.

## Steps

1. Read two real records. Note the longest name, the number of rows and the fields that are always empty.
2. Look at the site's other formats and the default Letter Head. Match their font and colours. Do not repeat what the Letter Head already prints.
3. If the user gave a sample, copy it: the same boxes in the same places, the same order, labels, columns, blank space and line colour. The sample wins over the looks and rules below. Take the values from fields. Go through the sample label by label and leave none out: where the DocType has no field for one, print the label as Static Text with an empty space, and tell the user which ones. When its boxes touch, use "Boxes that touch" in [LAYOUT.md](LAYOUT.md).
4. Pick one look from the table below. Do not ask the user about colours or fonts.
5. Copy the full example in [LAYOUT.md](LAYOUT.md), change the fields, and remove what the DocType does not have.
6. Render, look at the page, and go through the checklist.

| Look | Use it for | What is largest |
| --- | --- | --- |
| Statement | Invoice, order, quotation | Title, then the total at the bottom right |
| Amount first | Receipt, payment, salary slip | The amount, right under the title |
| Ledger | Tax documents, long tables | Nothing: a full grid and small text |
| Letter | Certificate, offer | A sentence with the values in it |
| Work sheet | Delivery note, pick list, job card | Item and quantity, with a `Blank` column to write in. No prices |
| Label | Item, batch, bin | One code or name, with a barcode under it |

## What to print

A request is often only a few words. Fill in the rest yourself: choose, make the format, then say in one or two lines what you chose and what can be changed. Ask only when the DocType is unclear. When the user does ask for something specific, it comes before anything in this guide.

Print what the reader needs to act on the document, when the record has it:

- **Identity:** what the document is, its number and its dates.
- **People:** who sent it and who receives it, with address, contact and tax ID.
- **Content:** the main table, or the main text.
- **Result:** the total, the decision or the status that matters, in words too when it is money.
- **Next step:** how to pay, where to deliver, who signs, the terms.

A document that goes with goods shows quantities and no prices. A document that asks for money shows how to pay.

## Rules

- **Sizes on A4:** title 24 to 28, names 14, normal text 12, footer 10, grand total 18. Use no other sizes. In the "Amount first" look the amount is 28 and the title 18.
- **Labels** are grey (`#6b7280`), values are dark. Hide the label when the value explains itself, such as an address.
- **Order:** title, then number and dates in one row, then the parties side by side, then the table, then terms on the left and totals on the right. In the number and dates row, give the document number about 1.4 times the width of the others so it does not wrap, and style every item the same.
- **Space:** 20 to 24 px between sections. Set it with the section's `margin`, and keep `"top": 16` on the first section so the title does not touch the letter head. Use space before lines, and lines before boxes.
- **Colour:** black and grey, plus one brand colour at most.
- **Tables:** text left, numbers right. 4 to 6 columns. Put the code, description or photo in the item's cell with `merged_fields`, not in new columns. Leave out a column nobody needs, such as a warehouse that is the same in every row. Always keep the quantity, and the rate and amount in a look that shows prices.
- **Extras:** a photo or a code goes in the item's cell. A QR code is a `Barcode` with `barcode_format: "QR"`, 20mm wide, top right. A signature is a line with the signer's role under it, bottom right, with `keep_together`.
- **To save space:** use smaller margins, less cell padding and merged columns. Never text under 10.
- **Totals:** only the grand total is large and bold, with a line above it. Hide zero rows with `visible_if`. The rows above it must add up to it.
- **Words:** "Bill to", "Amount due". Not the field's own label when it reads like a database. Never invent a tax number, bank account or slogan.
- **Leave out** system fields: naming series, owner, internal links, settings that only the office needs.

When you change an existing format, change only what was asked. When asked to improve it, keep the content and fix sizes, spacing, columns and totals with these rules. A default layout, which lists nearly every field of the DocType, is not a design: rebuild it with only what the reader needs. Judge that by what the field is for, not by two records: keep a useful optional field such as a reference number, because the print skips it when it is empty.

## Checklist

- The largest thing on the page is the right one.
- No number or heading wraps, and numbers line up.
- No label without a value, and no value printed twice.
- Nothing is cut, and nothing is alone on the last page.
- The record with the most rows and the one with the fewest both look right.

If you could not look at the page, say so.
