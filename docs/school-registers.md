# Sanskar Valley School | Admissions and registers

The principal's paper system has four working views. The daily diary answers “What came in today?” The class register answers “Which periods has this child paid for?” The family card shows the charges, receipts and remaining dues that parents can check. The staff register records arrivals and leave. The pilot preserves those views and shares a single record of each payment across the three fee views.

All amounts and labels in the example below are synthetic. Keep original registers, names, signatures, phone numbers, transaction references, photographs and database copies off GitHub.

## Admit a student

1. Create or select a parent account. Verify the family before linking siblings in different classes. A child can be admitted without a portal account. Until linked, collect for that student individually.
2. In **Admit student**, enter a new admission ID, name, class and first billable month. For each child, enter the applicable rates in rupees. The pilot has no official rate list.
3. Select school pickup/drop only for a rider. Enter the route or stop and monthly rate. Review the bill, edit if needed, then save. The student, rate plan and charges are saved together.
4. On **Collect fees**, fill that student's dues or allocate the actual amount across the family's open charges. Print the receipt. An unpaid assessment stays visible if the family pays later.

| Charge | At admission | Later |
| --- | --- | --- |
| Tuition | Three consecutive months, including the selected month | Monthly at the applicable rate |
| I-card | Once | No automatic repeat |
| Tie + belt | One combined amount | No automatic repeat |
| Exam | Separate amount for every admission | Enter any later exam explicitly |
| Conveyance | Same three months, only for riders | Monthly while the pickup/drop plan applies |
| Books, prior dues, other | Only when separately issued | Use **Overview → Fees** with the relevant month and fee type |

### Worked example

Suppose tuition is ₹875, the I-card ₹50, the tie and belt together ₹125, and the exam ₹250. Admission costs ₹3,050. A rider at ₹400 per month owes ₹1,200 more, bringing the total to ₹4,250. For a December start, three tuition and three conveyance lines cover December, January and February. The one-time items appear in December. Billing December again adds nothing. March adds ₹1,275 for the rider if rates are unchanged.

The three months can cross March. The class register and card group each charge by its own April–March session. The receipt groups the entire payment on the day it was recorded. Review the class and rate for any advance extending into the next session.

## Run the front desk

| Task | Procedure | Check |
| --- | --- | --- |
| Monthly billing | Select class and month and issue missing charges. For returning students first set a plan for the first unbilled month. | Review students skipped for missing plans and any existing amounts that differ. Repeating a run preserves prior bills. |
| Start or stop transport, or change rates | Save a new plan starting after the last billed tuition or conveyance month. Enter both monthly rates when applicable. | A non-rider has no route and no transport charge. A change affecting an already billed period requires review. |
| Cash | Select the student, enter the split and check the amount against cash received. Post once and print. | One reference links all allocations. Reopen that receipt to reprint. |
| UPI | The principal checks the school account independently, matches the amount and transaction reference, and confirms the credit before posting. | A duplicate reference is rejected. A parent screenshot alone is insufficient. The app does not contact a bank or initiate a transfer. |
| Partial payments | Enter only the amounts paid against the chosen months and heads. Leave the rest blank. | Open items retain their balances. A payment cannot exceed the selected dues. To prepay more months, issue those charges first. |
| Class register | Choose a class and the year in which April falls. Select a child for the detailed fee card. | The first figure is paid, the second is due. A dash means no assessed charge. The class is captured when billed. |
| Parent card | Open a linked student's card. Select the session, review the payment dates and receipt numbers, and print. | Session totals apply to the displayed charges. Earlier and later unpaid balances contribute to all-session dues. |
| Daily close | Choose the IST date. Count cash and match each UPI credit to its school receipt. Trace discrepancies using the child card and receipt. | Sum each receipt once. Compare cash and UPI separately. The daybook uses posting time, even when paying old or future months. |

**Example reconciliation.** A family pays ₹1,000 for two children. Allocate ₹600 to one child's tuition, ₹250 to the other's exam and ₹150 to the other's tuition. The diary has one ₹1,000 entry. The two cards show ₹600 and ₹400 against the same receipt. The register credits the appropriate class and month for each line. A later instalment creates another receipt.

A payment recorded in early April against a March invoice appears in April's diary and on the previous session's card. Historical cards show current settlement of that session's charges. They are not point-in-time financial statements.

## Staff register

- Teachers and support staff use the existing camera IN/OUT workflow. A principal can record an event with a reason. The server records IST. The daily overview retains the evidence review link.
- **Staff register** shows the two halves of the month, arrival and departure, Sundays, named holidays, casual leave, medical leave, unpaid leave and recorded absences. Totals cover the month and the April session through the selected month, including scheduled leave.
- A blank day remains unmarked. A check-in counts once, including duty on a closed day. Leave cannot coexist with a check-in or be charged on a closed day. Review the mark before clearing it. An OUT with no IN is rejected.
- There is no payroll deduction, biometric matching or stored handwritten signature in this register. Use the existing photo retention command under the school's approved retention policy.

## Data model and safeguards

| Record | Meaning and invariants |
| --- | --- |
| students, users | Admission ID identifies the child. An explicit parent link defines the shared account. Two unlinked students never form a family. Archive preserves history. |
| rate_plans | Effective month, monthly tuition, conveyance and route by child. The latest applicable plan drives each billing run. A plan continues until superseded or the student is archived. |
| fees | One positive amount in integer paise for a student, month and head. The head and billed class remain attached to the original invoice. |
| collections, payments | One manual receipt references the recording principal and optional private UPI reference. Each payment row allocates a positive amount to one fee. A legacy single payment can still stand alone. |
| fee_balances, ledger_entries | SQL views shared by the portal and registers. Live pilot totals include cash and manually checked UPI only. Simulated payments count only inside the isolated demo. |
| staff_events, staff_marks, closures | Original time events, one explicit leave or absence mark per person and date, and named closures. |
| audit | Records the actor and action for admissions, rate changes, billing, collections and attendance. Back up with the ledger. |

The server calculates charges again when the principal saves. A write lock surrounds balance checks and all allocations. The total must equal the sum allocated. Reposting the same collection form with identical data returns the original receipt. A fresh cash form is a separate transaction. Check the diary if a submission was interrupted.

Parents can view their linked children's cards. A combined receipt requires access to every included child. Teachers and support staff cannot open financial reports. The UPI reference stays in the principal's diary. Changing a guardian link affects access to historical student records, so verify the new relationship before editing.

## Upgrade and pilot checklist

1. Stop the app. Keep a private, restorable backup of the original SQLite database and a copy of the matching application version. Rehearse on a separate copy with synthetic records. Keep demo and regular database paths separate.
2. Run `python -m flask --app app init-db` with the intended environment selected. The migration rebuilds the two constrained tables inside a transaction, retains IDs and checks foreign keys. Rerunning it preserves existing billing lines.
3. Older single-month invoices are labelled **Tuition** with the student's class at migration. Review any mixed bills and earlier promotions before relying on class totals. Old records have no inferred transport plan.
4. Compare student counts, invoice and payment totals, outstanding balances, sample receipts and order links before and after. Verify the same records again after restarting. For rollback, stop writes, restore the saved database and matching code together, then reconcile any later entries.
5. For the paper cutover choose one agreed date. Reconcile the diary, class register and family cards. Record a verified opening balance once per student, or import the underlying open charges through a separately reviewed migration. Never count both. Flag ambiguous handwriting for the principal. Use the written transaction date even if the printed diary year differs.
6. Keep the paper process during a supervised parallel run. Review a rider, a non-rider, a cross-class family, a part payment, a holiday and a month boundary. Compare daily totals and individual balances before sign-off.

## Decisions still needed before live use

- Approve a class and route tariff schedule, admission exceptions, late joining and proration, exam frequency, holiday transport, concessions and treatment of March advances. The pilot accepts positive rates and assumes full months.
- Design reasoned corrections, linked reversals, refunds, discounts and unallocated credits with approval and audit history. The pilot supports one charge per fee type per student per month and no destructive ledger edits. Do not enter a fictitious offsetting payment to correct an error.
- Agree on receipt numbering, handling of backdated collections, bank reconciliation exceptions, end-of-day sign-off and period locks. The current close is a manual comparison.
- Confirm access reviews, staff notice, photo handling, encrypted backups and restore procedures. Test payment and privacy controls before using any real records. The application remains a local pilot.
