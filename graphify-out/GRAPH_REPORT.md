# Graph Report - backend  (2026-12-07)

## Corpus Check
- 143 files · ~71,339 words
- Verdict: corpus is large enough that graph structure adds value.
- Unclassified: 7 file(s) not represented in the graph (top: (none) 3, .example 2, .ini 1)

## Summary
- 1320 nodes · 4319 edges · 60 communities (50 shown, 10 thin omitted)
- Extraction: 87% EXTRACTED · 13% INFERRED · 0% AMBIGUOUS · INFERRED: 565 edges (avg confidence: 0.92)
- Token cost: 0 input · 0 output

## Graph Freshness
- Built from commit: `a28fd491`
- Run `git rev-parse HEAD` and compare to check if the graph is stale.
- Scope: backend structural graph; frontend, deployment files and product docs were inspected directly.
- Refresh from repository root (PowerShell): `$env:GRAPHIFY_OUT = (Resolve-Path graphify-out).Path; graphify update backend`.
- Graph health warning: 13 self-loop edges; no missing/dangling endpoints or same-endpoint collapse detected in this post-build JSON. Three SQL files lack `tree_sitter_sql`; 7 unsupported files and 4 symbol-free files are outside structural extraction.
- Incremental update retained 9 nodes from 2 still-existing files outside the current AST scan (fail-closed policy). Some community names are retained or renamed by hub rather than semantically reviewed. INFERRED edges remain navigation hints.
- Outputs are tracked working-tree changes; caches/machine-specific sidecars are ignored.

## Community Hubs (Navigation)
- feed/repository.py
- json
- get_collaborative_recommendations
- pytest
- posts/application.py
- ApplicationError
- .query
- Post
- test_feed_upload_api.py
- PostLike
- ApplicationError
- User
- posts/router.py
- verify_migrations.py
- seed_data.py
- exceptions.py
- test_auth_users_v1.py
- test_discovery_v1.py
- test_app.py
- auth/application.py
- feed/router.py
- Post
- migrate.py
- RequestIdMiddleware
- UnitOfWork
- test_content_v1.py
- comments/application.py
- create_app
- User
- factory.py
- setup_local_db.py
- test_auth_transactions.py
- security.py
- test_posts_transactions.py
- migration_policy.py
- Notification
- json
- AuthApplicationService
- users/domain.py
- db_schema.py
- config.py
- comments/schemas.py
- sqlalchemy_orm
- moderation/schemas.py
- get_user_profile_summary
- get_trending_tags
- get_posts_by_tag
- Session
- v1/__init__.py
- db/__init__.py
- pathlib
- Session
- BaseModel
- BaseModel
- Base
- Base
- Base

## God Nodes (most connected - your core abstractions)
1. `User` - 135 edges
2. `Post` - 74 edges
3. `ApplicationError` - 70 edges
4. `UnitOfWork` - 66 edges
5. `Comment` - 48 edges
6. `Notification` - 46 edges
7. `AuthApplicationService` - 44 edges
8. `ModerationRepository` - 38 edges
9. `PostLike` - 38 edges
10. `PostRepository` - 32 edges

## Surprising Connections (you probably didn't know these)
- `Expand, backfill, contract` --references--> `require_phase()`  [INFERRED]
  backend/alembic/README.md → backend/scripts/migration_policy.py
- `test_google_endpoints_return_declared_redirects()` --uses--> `AuthApplicationService`  [INFERRED]
  backend/tests/test_auth_users_v1.py → backend/app/modules/auth/application.py
- `test_logout_is_bodyless_and_forgot_password_is_generic_queued()` --uses--> `AuthApplicationService`  [INFERRED]
  backend/tests/test_auth_users_v1.py → backend/app/modules/auth/application.py
- `test_onboarding_routes_accept_authenticated_incomplete_user()` --indirect_call--> `require_active_verified_user()`  [INFERRED]
  backend/tests/test_auth_users_v1.py → backend/app/modules/auth/dependencies.py
- `test_detail_read_only_and_private_safe()` --uses--> `PostView`  [INFERRED]
  backend/tests/test_content_v1.py → backend/app/modules/posts/models.py

## Import Cycles
- None detected.

## Communities (60 total, 10 thin omitted)

### Community 0 - "feed/repository.py"
Cohesion: 0.13
Nodes (10): calculate_content_similarity(), calculate_tag_similarity(), calculate_text_similarity(), calculate_time_decay(), calculate_trending_score(), _extract_keywords_from_text(), get_trending_reason(), preprocess_text() (+2 more)

### Community 1 - "json"
Cohesion: 0.13
Nodes (33): build_current_user_response(), complete_profile(), create_session_tokens(), forgot_password(), get_me(), get_user_by_id(), google_callback(), login() (+25 more)

### Community 2 - "get_collaborative_recommendations"
Cohesion: 0.14
Nodes (9): calculate_follow_overlap(), calculate_post_overlap(), calculate_user_tag_similarity(), _parse_interest_tags(), calculate_user_similarity(), find_similar_users(), get_collaborative_recommendations(), get_personalized_feed() (+1 more)

### Community 3 - "pytest"
Cohesion: 0.06
Nodes (38): as_utc(), HealthResponse, ProblemDetails, PublicUserSummary, RootResponse, ValidationIssue, create_comment(), get_comments() (+30 more)

### Community 4 - "posts/application.py"
Cohesion: 0.21
Nodes (18): get_feed_rows(), normalize_tags(), slugify(), Bookmark, PostShare, PostTag, PostView, Tag (+10 more)

### Community 5 - "ApplicationError"
Cohesion: 0.06
Nodes (50): application_exception_handler(), ApplicationError, analytics_overview(), approve_post(), _approve_post(), _ban_author(), ban_user(), create_tag() (+42 more)

### Community 6 - ".query"
Cohesion: 0.13
Nodes (27): create_notification(), notify_admins(), notify_followers(), create_post(), delete_post(), get_post_detail(), get_post_or_404(), get_tags() (+19 more)

### Community 7 - "Post"
Cohesion: 0.08
Nodes (25): Comment, AdminAuditLog, Report, Post, test_profile_activity_hides_posts_viewer_cannot_access(), db(), seed(), sqlite_identifier() (+17 more)

### Community 8 - "test_feed_upload_api.py"
Cohesion: 0.14
Nodes (24): dispatch_one(), enqueue_email(), OutboxEvent, utcnow(), UnitOfWork, send_email_message(), count(), get_test_db() (+16 more)

### Community 9 - "PostLike"
Cohesion: 0.15
Nodes (7): calculate_profile_relevance_score(), _parse_tags_from_string(), analyze_user_profile(), get_profile_based_recommendations(), get_user_profile_summary(), PostLike, verify_api()

### Community 10 - "ApplicationError"
Cohesion: 0.16
Nodes (15): AuthApplicationService, AuthSession, google_login(), add_user(), count_commits(), db(), sqlite_identifier(), test_google_user_and_session_roll_back_together() (+7 more)

### Community 11 - "User"
Cohesion: 0.14
Nodes (25): create_access_token(), create_refresh_token(), _create_token(), assert_problem(), auth(), concrete_path(), http_api(), make_user() (+17 more)

### Community 12 - "posts/router.py"
Cohesion: 0.07
Nodes (21): Settings, main(), NoRedirect, request_json(), run_smoke(), config_env(), test_development_can_use_default_secret(), test_environment_overrides_dotenv() (+13 more)

### Community 13 - "verify_migrations.py"
Cohesion: 0.14
Nodes (8): apply_error_cors(), http_exception_handler(), problem(), register_exception_handlers(), unhandled_exception_handler(), validation_exception_handler(), api(), user()

### Community 14 - "seed_data.py"
Cohesion: 0.17
Nodes (17): collect_notifications(), FakeSession, make_comment(), make_post(), make_user(), test_admin_delete_post_notifies_author(), test_comment_and_reply_create_expected_notifications(), test_create_notification_builds_unread_notification() (+9 more)

### Community 15 - "exceptions.py"
Cohesion: 0.10
Nodes (6): assert_problem(), runtime_app(), test_factory_creates_independent_apps_without_io(), test_http_errors_keep_status_detail_and_headers(), test_oversized_upload_problem_preserves_configured_cors(), test_unhandled_errors_are_generic_logged_and_respect_cors()

### Community 16 - "test_auth_users_v1.py"
Cohesion: 0.21
Nodes (21): _activity_weight(), _affinity_score(), create_data(), _interaction_time(), _interest_set(), _lower(), _major_tag_hints(), _norm() (+13 more)

### Community 17 - "test_discovery_v1.py"
Cohesion: 0.10
Nodes (13): Follow, client(), make_app(), test_auth_user_routes_match_frozen_contract(), test_duplicate_follow_race_succeeds_only_after_existing_membership_is_confirmed(), test_follow_and_unfollow_are_idempotent_and_bodyless(), test_follow_does_not_swallow_unrelated_integrity_failure(), test_google_endpoints_return_declared_redirects() (+5 more)

### Community 18 - "test_app.py"
Cohesion: 0.16
Nodes (14): test_discovery_operation_ids_and_no_legacy_aliases(), test_discovery_requires_authentication(), test_nonempty_collaborative_keeps_ranking_flags_and_offset(), test_nonempty_trending_tags_aggregate_each_post_without_commit(), test_trending_scores_before_offset_and_has_stable_id_ties(), test_upload_enforces_exact_size_boundary_and_cleans_rejection(), test_upload_openapi_requires_a_binary_multipart_file(), test_upload_rejects_mismatched_or_unsupported_images() (+6 more)

### Community 19 - "auth/application.py"
Cohesion: 0.18
Nodes (7): configure_openapi(), create_app(), health_check(), register_middleware(), register_routers(), root(), test_problem_responses_have_server_generated_request_ids_and_auth_headers()

### Community 20 - "feed/router.py"
Cohesion: 0.06
Nodes (35): PaginationMeta, get_collaborative_recommendations_endpoint(), get_posts_feed(), get_profile_analysis_endpoint(), get_profile_recommendations_endpoint(), get_profile_summary_endpoint(), get_similar_posts_endpoint(), get_trending_suggestions() (+27 more)

### Community 21 - "Post"
Cohesion: 0.13
Nodes (11): frontend_import_graph(), has_frontend_invocation(), validate_frontend_inventory(), inventory_root(), rewrite_inventory(), schema(), test_inventory_covers_every_operation_with_truthful_status(), test_inventory_rejects_missing_or_duplicate_operations() (+3 more)

### Community 22 - "migrate.py"
Cohesion: 0.38
Nodes (3): canonical(), alembic_config(), main()

### Community 24 - "UnitOfWork"
Cohesion: 0.11
Nodes (12): decode_token(), verify_password(), require_available_user(), require_password(), require_public_user(), require_refresh_session(), require_reset_token(), should_reset_password() (+4 more)

### Community 25 - "test_content_v1.py"
Cohesion: 0.20
Nodes (9): build_password_reset_link(), build_verification_link(), EmailVerificationToken, PasswordResetToken, AuthRepository, create_email_verification_token(), create_password_reset_token(), send_password_reset_email() (+1 more)

### Community 26 - "comments/application.py"
Cohesion: 0.18
Nodes (14): set_bookmark(), bookmark_post(), create_post(), delete_post(), get_post_detail(), get_tags(), like_post(), record_view() (+6 more)

### Community 27 - "create_app"
Cohesion: 0.11
Nodes (16): canonical(), export_revision(), git(), main(), compare(), main(), read_trusted_baseline(), main() (+8 more)

### Community 28 - "User"
Cohesion: 0.13
Nodes (13): hash_password(), get_current_user(), require_active_verified_user(), require_role(), is_profile_completed(), UploadImageResponse, delete_read_notification(), get_my_notifications() (+5 more)

### Community 29 - "factory.py"
Cohesion: 0.15
Nodes (8): follow_user(), get_user_bookmarks(), get_user_comments(), get_user_posts(), get_user_profile(), _require_user(), UserRepository, test_user_visibility_and_bookmark_permissions_remain_scoped()

### Community 31 - "setup_local_db.py"
Cohesion: 0.19
Nodes (21): contract_digest(), validate_documentation(), block(), constraints(), example(), main(), meaning(), nullable() (+13 more)

### Community 32 - "test_auth_transactions.py"
Cohesion: 0.21
Nodes (10): build_comment_tree(), create_comment(), get_comments(), report_comment(), require_found(), require_unreported(), CommentRepository, normalize_report_reason() (+2 more)

### Community 33 - "security.py"
Cohesion: 0.21
Nodes (7): commits(), count(), test_follow_and_notification_commit_together_once(), test_follow_commit_failure_rolls_back_follow_and_notification(), test_follow_notification_failure_rolls_back_follow(), test_profile_update_commits_once_and_normalizes_fields(), users_db()

### Community 35 - "test_posts_transactions.py"
Cohesion: 0.15
Nodes (10): contract_projection(), frozen_contract(), main(), schema_name(), validate_implementation(), validate_references(), walk(), main() (+2 more)

### Community 36 - "migration_policy.py"
Cohesion: 0.21
Nodes (10): _current_profile(), get_my_profile(), _profile(), get_my_profile(), CurrentUserProfileResponse, FollowResponse, PublicUserProfileResponse, UpdateProfileRequest (+2 more)

### Community 38 - "Notification"
Cohesion: 0.12
Nodes (15): Notification, CreatePostRequest, PostBase, SharePostRequest, UpdatePostRequest, assert_no_share(), count(), test_like_and_bookmark_are_idempotent_memberships() (+7 more)

### Community 39 - "json"
Cohesion: 0.44
Nodes (6): collection(), test_postman_catalog_covers_runtime_operations_and_preserves_auth_and_status(), test_postman_embedded_response_definitions_match_generated_openapi(), without_annotations(), test_postman_environment_exports_have_no_credentials_ids_or_remote_origins(), test_postman_unsupported_integrations_are_explicitly_opt_in()

### Community 41 - "AuthApplicationService"
Cohesion: 0.14
Nodes (5): test_feed_keeps_query_validation(), test_feed_returns_only_active_posts_with_pagination_without_commit(), test_image_upload_saves_bytes_and_uses_configured_public_url(), test_trending_and_similar_responses_preserve_scores_flags_and_vietnamese_reasons(), posts_db()

### Community 43 - "db_schema.py"
Cohesion: 0.23
Nodes (8): delete_read_notification(), get_my_notifications(), mark_notification_read(), require_notification(), require_read(), NotificationRepository, NotificationResponse, test_notification_ownership_and_read_before_delete()

### Community 44 - "config.py"
Cohesion: 0.31
Nodes (7): create_database_if_missing(), get_database_url(), main(), parse_args(), quote_sqlserver_identifier(), run_seed(), run_upgrade()

### Community 45 - "comments/schemas.py"
Cohesion: 0.20
Nodes (10): CI and release workflow, Empty database and deploy step, Existing database adoption, Expand, backfill, contract, Verified baseline, Versioned SQL Server schema, downgrade(), upgrade() (+2 more)

### Community 49 - "moderation/schemas.py"
Cohesion: 0.24
Nodes (8): update_my_profile(), can_view_non_active_posts(), may_view_bookmarks(), normalize_interest_tags(), normalize_optional(), parse_interest_tags(), profile_payload(), require_follow_target()

### Community 50 - "get_user_profile_summary"
Cohesion: 0.39
Nodes (6): include_object(), run_migrations_offline(), run_migrations_online(), migrate(), review_autogenerate(), verify_version_step()

### Community 51 - "get_trending_tags"
Cohesion: 0.18
Nodes (11): differences(), split_batches(), baseline_snapshot(), validate_expand(), test_baseline_artifact_tampering_is_rejected(), test_expand_autogenerate_accepts_additive_changes(), test_expand_autogenerate_rejects_destructive_or_restrictive_changes(), test_frozen_live_baseline_and_offline_replay() (+3 more)

### Community 57 - "Session"
Cohesion: 0.29
Nodes (5): get_user_bookmarks(), get_user_comments(), get_user_posts(), get_user_profile(), update_my_profile()

### Community 58 - "v1/__init__.py"
Cohesion: 0.38
Nodes (6): collation_name(), column_sql(), index_keys(), qualified(), quote(), render_baseline()

### Community 60 - "db/__init__.py"
Cohesion: 0.18
Nodes (4): upload_image(), upload_image(), test_upload_bounds_reads_when_stream_is_larger_than_limit(), read()

### Community 63 - "pathlib"
Cohesion: 0.23
Nodes (4): lifespan(), calls(), test_domain_modules_never_commit_or_rollback(), test_routers_and_applications_do_not_construct_database_queries()

### Community 66 - "Session"
Cohesion: 0.29
Nodes (4): unfollow_user(), follow_response_state(), follow_user(), unfollow_user()

### Community 67 - "BaseModel"
Cohesion: 0.38
Nodes (5): upgrade(), inventory(), rows(), baseline_statements(), test_catalog_verification_refuses_sqlite()

### Community 68 - "BaseModel"
Cohesion: 0.40
Nodes (3): ConfigurationError, get_db(), normalize_database_url()

## Knowledge Gaps
- **1 isolated node(s):** `uitconnect-backend`
  These have ≤1 connection - possible missing edges or undocumented components. (Counts symbols only; 308 node(s) total have ≤1 connection when file, concept and rationale nodes are included.)
- **10 thin communities (<3 nodes) omitted from report** — run `graphify query` to explore isolated nodes.

## Suggested Questions
_Questions this graph is uniquely positioned to answer:_

- **Why does `User` connect `User` to `feed/repository.py`, `json`, `get_collaborative_recommendations`, `pytest`, `posts/application.py`, `ApplicationError`, `Post`, `PostLike`, `ApplicationError`, `User`, `verify_migrations.py`, `seed_data.py`, `test_auth_users_v1.py`, `test_discovery_v1.py`, `feed/router.py`, `UnitOfWork`, `test_content_v1.py`, `comments/application.py`, `factory.py`, `security.py`, `migration_policy.py`, `Notification`, `AuthApplicationService`, `db_schema.py`, `sqlalchemy_orm`, `Session`, `db/__init__.py`, `Session`?**
  _High betweenness centrality (0.161) - this node is a cross-community bridge._
- **Are the 89 inferred relationships involving `User` (e.g. with `AuthApplicationService` and `get_current_user()`) actually correct?**
  _`User` has 89 INFERRED edges - model-reasoned connections that need verification._
- **What connects `uitconnect-backend` to the rest of the system?**
  _1 weakly-connected nodes found - possible documentation gaps or missing edges._
- **Should `feed/repository.py` be split into smaller, more focused modules?**
  _Cohesion score 0.13333333333333333 - nodes in this community are weakly interconnected._
- **Why does `ApplicationError` connect `ApplicationError` to `test_auth_transactions.py`, `security.py`, `migration_policy.py`, `.query`, `Post`, `test_feed_upload_api.py`, `Notification`, `ApplicationError`, `db_schema.py`, `verify_migrations.py`, `db/__init__.py`, `sqlalchemy_orm`, `moderation/schemas.py`, `test_app.py`, `UnitOfWork`, `User`, `factory.py`?**
  _High betweenness centrality (0.049) - this node is a cross-community bridge._
- **Are the 45 inferred relationships involving `Post` (e.g. with `CommentRepository` and `calculate_content_similarity()`) actually correct?**
  _`Post` has 45 INFERRED edges - model-reasoned connections that need verification._
- **Should `json` be split into smaller, more focused modules?**
  _Cohesion score 0.12896405919661733 - nodes in this community are weakly interconnected._