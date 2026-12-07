Assignment submission: update Product Excel from Farmer Extract
Candidate: Dhruv Thakurella

1_Updated_Product_Excel/    Product_Details_XL_UPDATED.xlsx  - the updated catalogue (7 cells changed, all others identical)
2_Source_Code/product-sync/ Python tool, tests, config, Dockerfile, cron script
3_Documentation/            Approach_and_Execution_Steps.pdf (2 pages), README.md (full), EDGE_CASES.md
4_Reconciliation_Report/    Reconciliation_Report.xlsx - applied changes, held for review, unmatched, data-quality notes

To reproduce:  cd 2_Source_Code/product-sync && pip install -r requirements.txt
               python -m product_sync --product <Product Details XL.xlsx> --farmer <Farmer Extract XL.xlsx>
