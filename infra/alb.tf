# An internal load balancer: it has no public address. CloudFront reaches it
# through a VPC origin (see web.tf), so the API is not exposed to the internet
# except through CloudFront.

resource "aws_lb" "api" {
  name_prefix        = "aca-"
  internal           = true
  load_balancer_type = "application"
  subnets            = aws_subnet.private[*].id
  security_groups    = [aws_security_group.alb.id]

  # A suggestion request can run for minutes. The API sends a keep-alive byte
  # every 10 seconds, so this only needs to be comfortably above that.
  idle_timeout               = 120
  drop_invalid_header_fields = true
}

resource "aws_lb_target_group" "api" {
  name_prefix          = "aca-"
  vpc_id               = aws_vpc.main.id
  target_type          = "ip" # Fargate tasks register by IP address
  protocol             = "HTTP"
  port                 = 8000
  deregistration_delay = 30

  health_check {
    path                = "/healthz"
    matcher             = "200"
    interval            = 15
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 3
  }

  lifecycle {
    create_before_destroy = true
  }
}

resource "aws_lb_listener" "http" {
  load_balancer_arn = aws_lb.api.arn
  protocol          = "HTTP"
  port              = 80

  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api.arn
  }
}
