mock_provider "aws" {}

variables {
  budget_notification_email = "demo@example.invalid"
  budget_period_start_epoch = 1800000000
  budget_period_end_epoch   = 1801000000
}

run "budget_plan" {
  command = plan

  assert {
    condition = [
      for item in jsondecode(aws_cloudformation_stack.incidentlens_budgets.template_body).Resources.ProjectCheckpointBudget.Properties.NotificationsWithSubscribers :
      item.Notification.Threshold
    ] == [5, 10, 15, 20, 25]
    error_message = "The checkpoint budget must include all five spending thresholds."
  }

  assert {
    condition     = length(jsondecode(aws_cloudformation_stack.incidentlens_budgets.template_body).Resources.ProjectFinalBudget.Properties.NotificationsWithSubscribers) == 2
    error_message = "The final budget must alert on actual and forecast spending."
  }
}

run "invalid_budget_period" {
  command = plan

  variables {
    budget_period_start_epoch = 1801000000
    budget_period_end_epoch   = 1800000000
  }

  expect_failures = [aws_cloudformation_stack.incidentlens_budgets]
}
