#!/bin/bash

################################################################################
# NDAS Deployment Script
# Neurodevelopmental Assessment System
#
# This script automates common deployment tasks for NDAS
#
# Usage:
#   ./deploy.sh [command]
#
# Commands:
#   setup       - Initial deployment setup
#   update      - Update existing deployment
#   backup      - Create backup of database and media
#   check       - Run deployment checks
#   restart     - Restart application services
#   logs        - Show application logs
#   help        - Show this help message
#
################################################################################

set -e  # Exit on error

# Everything this script creates (database copies, media archives, logs) is
# private to this account. Files that other users must read, i.e. static files
# and the virtual environment, are made in a "umask 022" subshell instead.
umask 077

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m' # No Color

# Script configuration
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Functions
print_header() {
    echo -e "\n${BLUE}================================${NC}"
    echo -e "${BLUE}$1${NC}"
    echo -e "${BLUE}================================${NC}\n"
}

print_success() {
    echo -e "${GREEN}✓ $1${NC}"
}

print_error() {
    echo -e "${RED}✗ $1${NC}"
}

print_warning() {
    echo -e "${YELLOW}⚠ $1${NC}"
}

print_info() {
    echo -e "${BLUE}ℹ $1${NC}"
}

check_env_file() {
    if [ ! -f ".env" ]; then
        print_error ".env file not found!"
        print_info "Create it from a template, then edit it:"
        echo "  Development: python3 scripts/switch_env.py development"
        echo "  Production:  python3 scripts/switch_env.py production"
        echo "  All modes:   python3 scripts/switch_env.py --help"
        exit 1
    fi
    print_success ".env file found"
}

check_python() {
    if ! command -v python3 &> /dev/null; then
        print_error "Python 3 is not installed"
        exit 1
    fi
    print_success "Python $(python3 --version) found"
}

activate_venv() {
    if [ -d "venv" ]; then
        print_info "Activating virtual environment..."
        source venv/bin/activate
        print_success "Virtual environment activated"
    else
        print_warning "Virtual environment not found. Creating one..."
        ( umask 022; python3 -m venv venv )
        source venv/bin/activate
        print_success "Virtual environment created and activated"
    fi
}

install_dependencies() {
    print_info "Installing Python dependencies..."
    # The service may run as another user, which must be able to read these
    ( umask 022; pip install --upgrade pip && pip install -r requirements.txt )
    print_success "Dependencies installed"
}

# Create the private folders, and make secrets and patient data owner-only.
# Failures (e.g. a folder owned by the web server user) warn instead of stopping
# an update halfway.
secure_private_files() {
    local failed=0 file

    print_info "Creating and securing private directories..."
    mkdir -p logs media backups private_reports
    chmod 700 logs media backups private_reports || failed=1

    for file in .env db.sqlite3 db.sqlite3-wal db.sqlite3-shm db.sqlite3-journal; do
        if [ -f "$file" ]; then
            chmod 600 "$file" || failed=1
        fi
    done
    find backups -type f -exec chmod 600 {} + || failed=1
    # Old .env copies made by scripts/switch_env.py hold real secrets
    if [ -d ".env_backups" ]; then
        chmod 700 .env_backups || failed=1
        find .env_backups -type f -exec chmod 600 {} + || failed=1
    fi

    if [ "$failed" -eq 0 ]; then
        print_success "Owner-only in this app root: logs/, media/, backups/, private_reports/, .env, .env_backups/ and the SQLite database"
    else
        print_warning "Some private files could NOT be secured (see above). Other accounts may be able to read them."
        print_warning "As their owner or with sudo: folders 700, files 600."
    fi

    if [ -f ".env" ] && grep -qE '^[[:space:]]*MEDIA_ROOT[[:space:]]*=.*public_html' .env; then
        print_warning "MEDIA_ROOT in .env is inside public_html: patient files may be public. See DEPLOYMENT.md 1.6.3."
    fi
}

run_migrations() {
    print_info "Running database migrations..."
    python manage.py migrate
    print_success "Migrations completed"
}

collect_static() {
    print_info "Collecting static files..."
    # The web server must be able to read these, so not with umask 077
    ( umask 022; python manage.py collectstatic --noinput )
    print_success "Static files collected"
}

create_superuser() {
    print_info "Creating superuser account..."
    python manage.py createsuperuser
}

deployment_check() {
    print_info "Running deployment checks..."
    python manage.py check --deploy
    print_success "Deployment checks completed"
}

# Back up the database and the media folder named in the settings, and stop the
# script if any part fails: an update must not migrate without a backup.
make_backup() {
    local python=""

    if [ -n "${VIRTUAL_ENV:-}" ] && [ -x "$VIRTUAL_ENV/bin/python" ]; then
        python="$VIRTUAL_ENV/bin/python"
    elif [ -x "venv/bin/python" ]; then
        python="venv/bin/python"
    else
        print_error "Backup failed: no virtual environment. Activate the one that runs the app, then try again."
        exit 1
    fi

    print_info "Creating database and media backup..."
    if ! "$python" scripts/deploy_backup.py; then
        print_error "Backup failed. The script stops here; the database was not migrated."
        exit 1
    fi
    print_success "Database and media backup completed"
}

show_logs() {
    if [ -f "logs/django.log" ]; then
        tail -f logs/django.log
    else
        print_warning "No log file found at logs/django.log"
    fi
}

restart_services() {
    print_info "Restarting services..."

    # Check if running on systemd
    if systemctl list-units --type=service | grep -q ndas; then
        sudo systemctl restart ndas
        sudo systemctl status ndas
        print_success "NDAS service restarted"
    else
        print_warning "No systemd service found. Please restart manually."
    fi

    # Restart nginx if available
    if systemctl list-units --type=service | grep -q nginx; then
        sudo systemctl reload nginx
        print_success "Nginx reloaded"
    fi
}

setup_deployment() {
    print_header "NDAS Initial Deployment Setup"

    check_python
    check_env_file
    activate_venv
    install_dependencies
    secure_private_files
    run_migrations
    collect_static

    print_info "\nWould you like to create a superuser account? (y/n)"
    read -r response
    if [[ "$response" =~ ^[Yy]$ ]]; then
        create_superuser
    fi

    deployment_check

    print_header "Setup Complete!"
    print_success "NDAS has been successfully set up"
    print_info "\nNext steps:"
    echo "  1. Review the deployment checklist: python manage.py check --deploy"
    echo "  2. Test the application: python manage.py runserver"
    echo "  3. Configure your web server (Nginx/Apache)"
    echo "  4. Setup SSL certificate"
    echo "  5. Configure automated backups"
}

update_deployment() {
    print_header "NDAS Deployment Update"

    print_warning "This will update the deployment. Continue? (y/n)"
    read -r response
    if [[ ! "$response" =~ ^[Yy]$ ]]; then
        print_info "Update cancelled"
        exit 0
    fi

    check_python
    check_env_file
    secure_private_files
    activate_venv
    # Before the backup, which loads the new settings; packages do not touch the data
    install_dependencies
    make_backup
    run_migrations
    collect_static
    deployment_check

    print_warning ".env is readable only by its owner. If the service runs as another user, give"
    print_warning "that user read access BEFORE restarting, or the app will not start. For example:"
    echo "  sudo chgrp www-data .env && sudo chmod 640 .env"
    print_info "\nWould you like to restart services? (y/n)"
    read -r response
    if [[ "$response" =~ ^[Yy]$ ]]; then
        restart_services
    fi

    print_header "Update Complete!"
    print_success "NDAS has been successfully updated"
}

full_backup() {
    print_header "Creating Full Backup"

    check_env_file
    secure_private_files
    make_backup

    print_header "Backup Complete!"
    print_success "All backups created in: backups/"
}

show_help() {
    cat << EOF

NDAS Deployment Script

Usage: $0 [command]

Commands:
  setup       Initial deployment setup (first time)
  update      Update existing deployment
  backup      Create backup of database and media
  check       Run deployment checks
  restart     Restart application services
  logs        Show application logs (tail -f)
  help        Show this help message

Examples:
  $0 setup        # First time deployment
  $0 update       # Update after code changes
  $0 backup       # Create backup before changes
  $0 check        # Verify deployment configuration

To restore a backup, see "Restore a deploy.sh backup" in DEPLOYMENT.md

EOF
}

# Main script logic
case "$1" in
    setup)
        setup_deployment
        ;;
    update)
        update_deployment
        ;;
    backup)
        full_backup
        ;;
    check)
        print_header "Running Deployment Checks"
        check_env_file
        activate_venv
        deployment_check
        ;;
    restart)
        restart_services
        ;;
    logs)
        show_logs
        ;;
    help|--help|-h)
        show_help
        ;;
    *)
        print_error "Unknown command: $1"
        show_help
        exit 1
        ;;
esac

exit 0
