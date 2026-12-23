terraform {
  required_version = ">= 1.5"

  required_providers {
    docker = {
      source  = "kreuzwerker/docker"
      version = "~> 3.0"
    }
  }
}

provider "docker" {
  host = var.docker_host
}

# Le réseau et les volumes sont externes à Compose : Terraform les crée avant
# `docker compose up`, et `docker compose down` ne les supprime pas.
resource "docker_network" "scilens" {
  name = var.project_name
}

resource "docker_volume" "postgres_data" {
  name = "${var.project_name}_postgres_data"

  lifecycle {
    # Un volume créé par Compose porte des labels Compose; les ignorer évite
    # de le recréer (et de perdre ses données) après un `terraform import`.
    ignore_changes = [labels]
  }
}

resource "docker_volume" "prometheus_data" {
  name = "${var.project_name}_prometheus_data"

  lifecycle {
    ignore_changes = [labels]
  }
}

resource "docker_volume" "grafana_data" {
  name = "${var.project_name}_grafana_data"

  lifecycle {
    ignore_changes = [labels]
  }
}
