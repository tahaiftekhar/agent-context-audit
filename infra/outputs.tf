output "site_url" {
  description = "Where the app is served."
  value       = "https://${aws_cloudfront_distribution.main.domain_name}"
}

output "ecr_repository_url" {
  description = "Push the API image here."
  value       = aws_ecr_repository.api.repository_url
}

output "web_bucket" {
  description = "Upload the web build (web/dist) here."
  value       = aws_s3_bucket.web.bucket
}

output "cloudfront_distribution_id" {
  description = "For cache invalidation after a web deploy."
  value       = aws_cloudfront_distribution.main.id
}

output "ecs_cluster" {
  value = aws_ecs_cluster.main.name
}
