# Sample Android Project Fixture

This is a minimal Android project used for testing the Droid RAG indexer.

## Structure

- `app/` — Main application module
  - `src/main/kotlin/` — Kotlin source files
  - `src/main/java/` — Java source files
  - `src/main/res/` — Android resources
  - `build.gradle.kts` — Module build configuration

## Key Classes

- `UserRepository` — Data access layer with caching
- `MainActivity` — Entry point activity
- `MainViewModel` — ViewModel for main screen
- `NetworkUtils` — Java utility for connectivity checks
