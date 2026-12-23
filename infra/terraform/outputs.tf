output "network_name" {
  description = "Réseau Docker utilisé par Compose."
  value       = docker_network.scilens.name
}

output "volume_names" {
  description = "Volumes Docker persistants."
  value = [
    docker_volume.postgres_data.name,
    docker_volume.prometheus_data.name,
    docker_volume.grafana_data.name,
  ]
}

output "api_url" {
  description = "Point d'entrée HTTP de l'API (Traefik), après docker compose up."
  value       = "http://127.0.0.1:8080"
}

output "grafana_url" {
  description = "Interface Grafana, après docker compose up."
  value       = "http://127.0.0.1:3001"
}
