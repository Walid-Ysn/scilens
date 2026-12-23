variable "project_name" {
  description = "Nom du projet Compose. Les volumes sont préfixés par ce nom."
  type        = string
  default     = "scilens"
}

variable "docker_host" {
  description = "Point d'accès du démon Docker. Laisser null pour utiliser DOCKER_HOST ou le socket par défaut. Sous Windows : npipe:////./pipe/docker_engine ; sous Linux : unix:///var/run/docker.sock."
  type        = string
  default     = null
}
