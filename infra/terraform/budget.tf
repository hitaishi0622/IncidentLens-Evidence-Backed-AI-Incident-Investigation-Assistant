terraform {
  required_version = ">= 1.6.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

variable "budget_notification_email" {
  description = "Email address that receives AWS cost-budget alerts"
  type        = string
  sensitive   = true
}

variable "budget_period_start_epoch" {
  description = "UTC start of this project's fixed AWS budget period (Unix epoch seconds)"
  type        = number

  validation {
    condition     = var.budget_period_start_epoch > 0
    error_message = "The project budget start must be a positive Unix timestamp in seconds."
  }
}

variable "budget_period_end_epoch" {
  description = "UTC end of this project's fixed AWS budget period (Unix epoch seconds)"
  type        = number

  validation {
    condition     = var.budget_period_end_epoch > 0
    error_message = "The project budget end must be a positive Unix timestamp in seconds."
  }
}

variable "aws_region" {
  description = "AWS region for the project's Terraform resources"
  type        = string
  default     = "eu-north-1"
}

provider "aws" {
  region = var.aws_region
}

locals {
  project_budget_period = {
    Start = { Ref = "ProjectPeriodStart" }
    End   = { Ref = "ProjectPeriodEnd" }
  }

  project_budget_limit = {
    Amount = "30"
    Unit   = "USD"
  }

  checkpoint_notifications = [
    for threshold in [5, 10, 15, 20, 25] : {
      Notification = {
        NotificationType   = "ACTUAL"
        ComparisonOperator = "GREATER_THAN"
        Threshold          = threshold
        ThresholdType      = "ABSOLUTE_VALUE"
      }
      Subscribers = [
        {
          SubscriptionType = "EMAIL"
          Address          = { Ref = "NotificationEmail" }
        }
      ]
    }
  ]
}

resource "aws_cloudformation_stack" "incidentlens_budgets" {
  name = "incidentlens-project-budgets"

  parameters = {
    NotificationEmail  = var.budget_notification_email
    ProjectPeriodStart = tostring(var.budget_period_start_epoch)
    ProjectPeriodEnd   = tostring(var.budget_period_end_epoch)
  }

  template_body = jsonencode({
    AWSTemplateFormatVersion = "2010-09-09"
    Description              = "IncidentLens fixed-period project spend alerts"
    Parameters = {
      NotificationEmail = {
        Type = "String"
      }
      ProjectPeriodStart = {
        Type = "Number"
      }
      ProjectPeriodEnd = {
        Type = "Number"
      }
    }
    Resources = {
      ProjectCheckpointBudget = {
        Type = "AWS::Budgets::Budget"
        Properties = {
          Budget = {
            BudgetName  = "incidentlens-project-checkpoints"
            BudgetLimit = local.project_budget_limit
            BudgetType  = "COST"
            TimeUnit    = "CUSTOM"
            TimePeriod  = local.project_budget_period
          }
          NotificationsWithSubscribers = local.checkpoint_notifications
        }
      }
      ProjectFinalBudget = {
        Type = "AWS::Budgets::Budget"
        Properties = {
          Budget = {
            BudgetName  = "incidentlens-project-cap"
            BudgetLimit = local.project_budget_limit
            BudgetType  = "COST"
            TimeUnit    = "CUSTOM"
            TimePeriod  = local.project_budget_period
          }
          NotificationsWithSubscribers = [
            for notification_type in ["ACTUAL", "FORECASTED"] : {
              Notification = {
                NotificationType   = notification_type
                ComparisonOperator = "GREATER_THAN"
                Threshold          = 30
                ThresholdType      = "ABSOLUTE_VALUE"
              }
              Subscribers = [
                {
                  SubscriptionType = "EMAIL"
                  Address          = { Ref = "NotificationEmail" }
                }
              ]
            }
          ]
        }
      }
    }
  })

  lifecycle {
    precondition {
      condition     = var.budget_period_start_epoch < var.budget_period_end_epoch
      error_message = "budget_period_start must be earlier than budget_period_end."
    }
  }
}
