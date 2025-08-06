import os
import pickle
import csv
import io
from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaIoBaseDownload

# --- Configuration ---
# If modifying these scopes, delete the file token.pickle.
# This scope grants read-only access to Drive, which is sufficient for downloading.
SCOPES = ['https://www.googleapis.com/auth/drive.readonly']

# MimeType mapping for exporting Google Workspace files
EXPORT_MIMETYPES = {
    'application/vnd.google-apps.document': {
        'type': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
        'ext': '.docx'
    },
    'application/vnd.google-apps.spreadsheet': {
        'type': 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
        'ext': '.xlsx'
    },
    'application/vnd.google-apps.presentation': {
        'type': 'application/vnd.openxmlformats-officedocument.presentationml.presentation',
        'ext': '.pptx'
    },
    'application/vnd.google-apps.drawing': {
        'type': 'image/png',
        'ext': '.png'
    },
    # Add other Google Apps formats if needed
}

def authenticate():
    """Handles user authentication for Google APIs."""
    creds = None
    if os.path.exists('token.pickle'):
        with open('token.pickle', 'rb') as token:
            creds = pickle.load(token)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file('credentials.json', SCOPES)
            creds = flow.run_local_server(port=0)
        with open('token.pickle', 'wb') as token:
            pickle.dump(creds, token)
    return creds

def download_file(service, file_id, file_name, file_mime_type, download_path):
    """
    Downloads a single file from Google Drive.
    Handles both standard files and Google Workspace file exports.
    """
    # Sanitize the file name to be safe for file systems
    safe_file_name = "".join([c for c in file_name if c.isalpha() or c.isdigit() or c in (' ', '.', '_')]).rstrip()
    
    # Check if the file is a Google Workspace file that needs to be exported
    if file_mime_type in EXPORT_MIMETYPES:
        export_config = EXPORT_MIMETYPES[file_mime_type]
        export_mime_type = export_config['type']
        export_ext = export_config['ext']
        
        # Append the correct extension for the exported file
        if not safe_file_name.endswith(export_ext):
            safe_file_name += export_ext
            
        print(f"  > Exporting '{file_name}' as '{safe_file_name}'...")
        request = service.files().export_media(fileId=file_id, mimeType=export_mime_type)
    else:
        # It's a regular file, download it directly
        print(f"  > Downloading '{file_name}'...")
        request = service.files().get_media(fileId=file_id)

    file_path = os.path.join(download_path, safe_file_name)
    
    # Use a MediaIoBaseDownload to handle the download in chunks
    try:
        with io.FileIO(file_path, 'wb') as fh:
            downloader = MediaIoBaseDownload(fh, request)
            done = False
            while not done:
                status, done = downloader.next_chunk()
                print(f"    - Download {int(status.progress() * 100)}%.")
        print(f"  > Successfully saved to '{file_path}'")
    except HttpError as error:
        print(f"  > An error occurred: {error}")
    except Exception as e:
        print(f"  > An error occurred while saving the file: {e}")


def main():
    """
    Main function to read the CSV and orchestrate the download process.
    """
    # --- Get User Input ---
    csv_path = input("Enter the path to your google_drive_report.csv file: ")
    if not os.path.exists(csv_path):
        print(f"Error: The file '{csv_path}' was not found.")
        return

    download_dir = input("Enter the path to the download directory: ")
    if not os.path.exists(download_dir):
        print(f"Directory '{download_dir}' not found. Creating it.")
        os.makedirs(download_dir)

    # --- Authenticate and Build Service ---
    creds = authenticate()
    service = build('drive', 'v3', credentials=creds)
    
    # --- Read CSV and Process Files ---
    files_to_download = []
    try:
        with open(csv_path, 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            for row in reader:
                file_path = row.get('File Path', '')
                file_type = row.get('File Type', '')
                # Filter for files (not folders) that are in "Shared with me"
                if "Shared with me" in file_path and "folder" not in file_type:
                    link = row.get('Link to File', '')
                    if not link:
                        continue
                    # Extract file ID from the link
                    file_id = link.split('/d/')[1].split('/')[0]
                    files_to_download.append({
                        'id': file_id,
                        'name': row.get('File Name'),
                        'mimeType': file_type
                    })
    except FileNotFoundError:
        print(f"Error: Could not find the CSV file at '{csv_path}'")
        return
    except Exception as e:
        print(f"An error occurred while reading the CSV file: {e}")
        return

    if not files_to_download:
        print("No shared files found to download in the report.")
        return

    print(f"\nFound {len(files_to_download)} shared files to download.")
    
    for file_info in files_to_download:
        download_file(
            service=service,
            file_id=file_info['id'],
            file_name=file_info['name'],
            file_mime_type=file_info['mimeType'],
            download_path=download_dir
        )
    
    print("\nDownload process finished.")

if __name__ == '__main__':
    main()
