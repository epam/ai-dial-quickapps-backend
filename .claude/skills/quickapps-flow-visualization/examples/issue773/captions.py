"""Hand-written step descriptions for the #773 worked example, keyed "Class.method".

The part a tool cannot know: what the step does with THIS scenario's data. Example data: a project
chat, the file projects/b/My Project/files/context/notes.md, the model's write_file(path='notes.md').
Rules: one or two sentences, at most ~170 characters (three lines in the diagram), concrete values."""

CAPTIONS: dict[str, str] = {
    # ------------------------------------------------------------------ file: read flow
    "_FileArgumentTransformer.transform": (
        "The model called a tool with path = 'file:text::projects/b/My Project/files/context/notes.md'. "
        "The transformer walks the call's arguments and looks for values that start with file:."
    ),
    "_FileArgumentTransformer._resolve_value_and_log": (
        "A wrapper around resolving one value: logs the length of the result afterwards "
        "(the content itself is logged only when LOG_PAYLOADS is on)."
    ),
    "_FileArgumentTransformer._resolve_value": (
        "The regex extracted the prefix 'text' and the URL. Each prefix has its own handler: "
        "text returns a string, base64 and data return encoded bytes, url returns the link as is."
    ),
    "FilePrefixHandlers.handle_text": (
        "Downloads the bytes, checks by signature that it is not PNG/PDF/ZIP, decodes as UTF-8. "
        "For a binary file it returns an error that suggests file:data:: or file:base64::."
    ),
    "FileLoaderService.load": (
        "The single 'URL to bytes' entry point. Looks in the request cache and in loads already running "
        "for the same URL first, and only then starts a load as a separate task."
    ),
    "StateHolder.get_file_data": (
        "Per-request cache of bytes, keyed by the canonical URL. "
        "A miss here: this file has not been read in this request yet."
    ),
    "FileLoaderService.__do_load": "Picks the source: extension sources first (skill://...), then the URL type.",
    "url_classification.classify_url": (
        "The URL starts with projects/, so it counts as a DIAL path, not an external link "
        "(an external one would be fetched over HTTP) and not a path in the agent's home folder."
    ),
    "FileLoaderService.__load_dial": "The URL is a DIAL path: asks the file service to download it.",
    "DialFileService.download_file": (
        "Downloads once per request: checks the cache again, calls the storage, then caches the bytes "
        "together with the metadata. The ETag from the metadata is what the edit tool sends as If-Match."
    ),
    "RoutedFileStorage.download": (
        "The storage router. It does not read the file itself; it decides which of two storages gets the URL: "
        "v1 for files/..., the project storage for projects/...."
    ),
    "RoutedFileStorage._route": (
        "The 'project or not' branch: the URL starts with projects/, so it must be found out whether "
        "it is this chat's project or someone else's."
    ),
    "project_context.current_project_url": (
        "Question 'is this a file of the CURRENT project?' - first place. Another project is refused with "
        "'current project only'. Our own project yields the canonical URL the project storage understands."
    ),
    "ProjectContext.contains": "Is the path inside the root projects/b/My Project/ (and does it not escape through '..').",
    "ProjectFileStorage.download": "The project storage. Before reading, checks that the agent may read this path at all.",
    "ProjectFileStorage.__ensure_readable": (
        "The agent reads only context/ and artifacts/ of its project. PROJECT.md and conversations/ are closed "
        "even when the file exists."
    ),
    "ProjectContext.can_read": (
        "Project question - second place, now about the readable zone. "
        "The path context/notes.md is inside context/, so reading is allowed."
    ),
    "ProjectFilesClient.stream": (
        "Opens a streamed read through the v2 projects API. Projects have their own client and their own API "
        "version, not the one plain files use."
    ),
    "ProjectFilesClient._options": "Builds the URL and request options, checking the path for '..' once more on the way.",
    "project_context.has_unsafe_segments": (
        "Checks the path for '..' and '.'. The same question about the shape of the path is asked in several "
        "places: inside contains, inside can_read and in the projects client."
    ),
    "ProjectFileStorage.__download": "Reads the response stream and builds the metadata from the headers.",
    "project_file_storage.read_within_size_limit": (
        "Reads the response body in chunks and stops as soon as the size exceeds the configured limit."
    ),
    "file_storage.ensure_within_size_limit": "Raises FileTooLargeError when the size is above the limit.",
    "project_files.project_file_metadata": (
        "Projects have no separate metadata call, so the type, size and ETag are built from the response headers."
    ),
    "StateHolder.store_file_data": (
        "Stores the downloaded bytes and metadata in the request cache: reading this file again "
        "in the same request will not go to Core."
    ),
    # ------------------------------------------------------------------ file: read, no project
    "V1FileStorage.download": (
        "The storage of plain files (v1). First asks for the metadata to check the size against the limit, "
        "then for the content itself: two requests instead of the one a project needs."
    ),
    "aidial_client.get_metadata": "GET /v1/metadata/files/...: size, type and ETag of the file.",
    "aidial_client.download": "GET /v1/files/...: the content of the file.",
    "aidial_client.aget_content": "Reads the whole response body into memory.",
    "aidial_client.stream": "Opens a streamed read request.",
    "aidial_client.request": "Sends the request.",
    # ------------------------------------------------------------------ write flow
    "StagedBaseTool.arun": (
        "The model called write_file(path='notes.md', content='hello'). The tool base class shows the stage "
        "in the UI and calls the implementation."
    ),
    "_WriteFileTool._run_in_stage_async": (
        "The write implementation: turns the relative path into an absolute URL, writes the file and returns "
        "the short path to the model."
    ),
    "HomePathResolver.resolve_write_url": (
        "'notes.md' + the home folder -> an absolute URL. In a project the home is the project's artifacts/ "
        "(agent_home_dir from the config is ignored); outside a project it is files/{appdata}/{agent_home_dir}."
    ),
    "HomePathResolver.to_display_path": (
        "The reverse conversion for the model: shows the path in its short form. It also has to find out "
        "whether we are in a project - one more project question."
    ),
    "DialFileService.write_file": (
        "Writes in 'create, do not overwrite' mode: If-None-Match: *, an error if the file exists. "
        "After the write it drops the cache entry for this URL."
    ),
    "RoutedFileStorage.upload": "The same router as for reading: picks the storage by the URL prefix.",
    "ProjectFileStorage.upload": (
        "Checks the precondition by hand: for projects Core compares the ETag of the whole project, not of the "
        "file, so 'does the file exist?' is a separate GET, then a PUT. Not atomic."
    ),
    "ProjectFilesClient.file_etag": "A GET of the file only for its ETag: to find out whether the file exists.",
    "ProjectFilesClient.put": "A PUT of the content through the v2 projects API.",
    "StateHolder.invalidate_file_data": "Drops the cache entry of this URL so the next read sees the new content.",
    # ------------------------------------------------------------------ target-state classes (from the design doc)
    "FileLayout.resolve_read": (
        "The canonical URL for reading. Another project is rejected (FOREIGN_PROJECT); inside a project only "
        "context/ and artifacts/ are allowed - a rule that today is spread over three classes."
    ),
    "FileLayout.resolve_write": (
        "The single answer to 'where to write': relative path + home (artifacts/ in a project, "
        "files/{appdata}/{agent_home_dir} outside) -> canonical URL. '..' and leaving the root are rejected."
    ),
    "FileLayout.to_display_path": (
        "The reverse conversion for the model. It uses the same knowledge of roots as resolve_write, "
        "so there is no second place that asks 'is this a project?'."
    ),
    "UnifiedFileStorage.download": (
        "One storage for files/, projects/ and skills/: takes the URL as is and calls /v1/{URL}. "
        "It knows nothing about projects - access to a project is the layout's job."
    ),
    "UnifiedFileStorage.upload": (
        "A single PUT with If-None-Match: * ('create, do not overwrite'). Core checks the ETag of the file "
        "itself, so the preliminary GET is not needed."
    ),
    "aidial_client.upload": "Sends the PUT with the If-None-Match header.",
}
