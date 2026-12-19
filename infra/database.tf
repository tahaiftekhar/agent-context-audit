# The password is generated here and handed to the tasks through an SSM
# SecureString parameter. It is in Terraform state, so keep the state private.
resource "random_password" "db" {
  length  = 32
  special = false
}

resource "aws_ssm_parameter" "db_password" {
  name  = "/${var.name}/db-password"
  type  = "SecureString"
  value = random_password.db.result
}

# The salt for hashing visitor IPs in the rate limiter. Every API task must
# use the same one.
resource "random_password" "rate_limit_salt" {
  length  = 32
  special = false
}

resource "aws_ssm_parameter" "rate_limit_salt" {
  name  = "/${var.name}/rate-limit-salt"
  type  = "SecureString"
  value = random_password.rate_limit_salt.result
}

resource "aws_db_subnet_group" "main" {
  name_prefix = "${var.name}-"
  subnet_ids  = aws_subnet.private[*].id
}

resource "aws_db_instance" "main" {
  identifier_prefix = "${var.name}-"

  engine                     = "postgres"
  engine_version             = "17" # newest 17.x; minor upgrades are automatic
  auto_minor_version_upgrade = true
  instance_class             = var.db_instance_class

  allocated_storage = 20
  storage_type      = "gp3"
  storage_encrypted = true

  db_name  = "aca"
  username = "aca"
  password = random_password.db.result

  db_subnet_group_name   = aws_db_subnet_group.main.name
  vpc_security_group_ids = [aws_security_group.db.id]
  publicly_accessible    = false
  multi_az               = false # one zone: cheaper, and a short outage is acceptable here

  backup_retention_period   = 7
  deletion_protection       = var.db_deletion_protection
  skip_final_snapshot       = false
  final_snapshot_identifier = "${var.name}-final"
}
