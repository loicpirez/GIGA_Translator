# GIGA Translator

A simplified, automated toolset for extracting, translating, and repacking NeXAS game scripts (`.pac` files).

## Setup

1.  Place your `Script.pac` file(s) into the `input/` folder.
2.  Ensure you have Python 3 installed.
3.  (Optional) Install Zstandard for original compression matching:
    ```bash
    pip install zstandard
    ```

## Usage

### 1. Extract and Convert to JSON
Run the extraction command:

```bash
python3 auto_translate.py unpack
```

This will:
-   Unpack all `.pac` files found in `input/`.
-   Convert all script files (`.bin`) into editable JSON files.
-   Save the JSON files in `output/json/`.

### 2. Translate
Open the files in `output/json/` with a text editor (VS Code, Notepad++, etc.) and translate the text inside the quotes.

**Example:**
```json
[
  "Original Text",
  "Your Translation"
]
```

*Note: Do not rename files or delete the `.footer` files adjacent to the JSONs.*

### 3. Repack
Run the repacking command:

```bash
python3 auto_translate.py pack
```

This will:
-   Inject your translated JSON text back into the script binaries.
-   Repack the binaries into new `.pac` files.
-   Save the new files in `output/packed/`.

Done! Copy the new `.pac` file back to your game folder.

## Folders
-   **input/**: Place original `.pac` files here.
-   **output/json/**: Extracted text files for editing.
-   **output/packed/**: Final repacked `.pac` files appear here.
-   **tmp/**: Temporary working files (do not touch).

