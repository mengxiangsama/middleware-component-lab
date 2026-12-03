resource "terraform_data" "warehouse_job" {
  input = {
    warehouse = "east"
    job       = "reconcile-shipments"
  }
}
