resource "terraform_data" "warehouse_reconciliation" {
  input = {
    warehouse = "east"
    job       = "reconcile-shipments"
  }
}
