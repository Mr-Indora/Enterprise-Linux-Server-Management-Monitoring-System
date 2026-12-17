# Ansible deployment

This role installs ELSM's existing Python package and hardened systemd units. It does not change firewalld, SELinux policy, partitions, LVM or filesystems. The example inventory is a documentation placeholder and is not a runnable target.

Use Ansible Vault for `elsm_monitor_api_token`, agent token values, and `elsm_monitor_webhook_token`. Supply `elsm_monitor_agent_tokens` as a mapping of node IDs to unique credentials. When configuring remote notifications, set `elsm_monitor_webhook_allowed_hosts` to comma-separated exact DNS names and use HTTPS. For optional off-host backup, set `elsm_monitor_backup_rsync_target` and configure the elsm user's SSH private key and known_hosts out of band. Install rsync on the target only if that feature is used.

Run syntax and lint validation from the repository root:

```sh
ansible-playbook --syntax-check -i ansible/inventory.example.ini ansible/site.yml
ansible-lint --offline ansible/site.yml
```

No disposable supported Linux target was available for applying the role twice. Syntax and lint are not deployment or idempotency evidence.
