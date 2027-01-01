# Infrastructure Terraform

Terraform crée le réseau Docker `scilens` et les volumes persistants utilisés par `compose.yaml` : PostgreSQL, Prometheus et Grafana. Compose reste responsable des conteneurs applicatifs et de supervision. Le réseau et les volumes sont déclarés `external` dans Compose : `docker compose down` ne les supprime pas.

## Prérequis

- Terraform 1.5 ou plus récent (`brew tap hashicorp/tap && brew install hashicorp/tap/terraform` sur macOS).
- Un démon Docker accessible (Docker Desktop sur macOS ou Windows).

Sous Windows (PowerShell), indiquez le point d'accès Docker :

```powershell
$env:DOCKER_HOST = "npipe:////./pipe/docker_engine"
```

Sous macOS (Docker Desktop) et sous Linux, le socket par défaut suffit : ne définissez pas `DOCKER_HOST`.

## Utilisation

À la racine du dépôt, sous Windows (PowerShell) :

```powershell
terraform -chdir=infra/terraform init
terraform -chdir=infra/terraform apply
docker compose up --build -d
```

Sous macOS (Terminal zsh) :

```bash
cp .env.example .env   # si ce n'est pas déjà fait : renseigner POSTGRES_PASSWORD et JWT_SECRET
terraform -chdir=infra/terraform init
terraform -chdir=infra/terraform apply
docker compose up --build -d
curl http://localhost:8080/api/health
```

Sans `DOCKER_HOST`, Terraform et Compose utilisent le socket de Docker Desktop. Les commandes de vérification, de migration et de destruction ci-dessous sont identiques sur macOS.

Pour vérifier sans appliquer :

```powershell
terraform -chdir=infra/terraform fmt -check
terraform -chdir=infra/terraform validate
terraform -chdir=infra/terraform plan
```

## Migration d'un volume existant

Si le volume `scilens_postgres_data` existe déjà (créé par Compose avant Terraform), sauvegardez-le d'abord. Les labels Compose sont ignorés par Terraform (`ignore_changes = [labels]`), donc l'import conserve le volume :

```powershell
docker compose down
terraform -chdir=infra/terraform init
terraform -chdir=infra/terraform import docker_volume.postgres_data scilens_postgres_data
terraform -chdir=infra/terraform plan
docker compose up --build -d
```

Vérifiez que `plan` n'annonce pas de destruction du volume avant de continuer. Sans import, `terraform apply` échoue si le volume existe déjà.

## Destruction

```powershell
terraform -chdir=infra/terraform destroy
```

`destroy` supprime le réseau et les volumes (donc les données PostgreSQL, les métriques et la configuration Grafana). Arrêtez d'abord `docker compose down`.

Le fichier d'état `terraform.tfstate` et le dossier `.terraform/` restent locaux et ne sont pas commités.
