import os.path
import pickle

from google.auth.transport.requests import Request
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# --- Configuration ---
# If modifying these scopes, delete the file token.pickle.
# These scopes grant read-only access to Drive and full access to Sheets
# (to create and write to the report).
SCOPES = [
    'https://www.googleapis.com/auth/drive.readonly',
    'https://www.googleapis.com/auth/spreadsheets'
]

def authenticate():
    """
    Handles user authentication for Google APIs.
    Creates a 'token.pickle' file to store credentials for subsequent runs.
    """
    creds = None
    # The file token.pickle stores the user's access and refresh tokens. It's
    # created automatically when the authorization flow completes for the first time.
    if os.path.exists('token.pickle'):
        with open('token.pickle', 'rb') as token:
            creds = pickle.load(token)

    # If there are no (valid) credentials available, let the user log in.
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            # You must have a 'credentials.json' file downloaded from your
            # Google Cloud project for this to work.
            flow = InstalledAppFlow.from_client_secrets_file('credentials.json', SCOPES)
            creds = flow.run_local_server(port=0)
        # Save the credentials for the next run
        with open('token.pickle', 'wb') as token:
            pickle.dump(creds, token)
    return creds

def get_drive_files(service, user_email):
    """
    Retrieve a list of all non-trashed files from Google Drive, including their paths.
    
    Args:
        service: An authorized Google Drive API service object.
        user_email: The email address of the authenticated user.
        
    Returns:
        A list of lists, where each inner list contains details for one file.
    """
    print("Fetching files from Google Drive... This may take a while depending on the number of files.")
    files_data = []
    path_cache = {} # Cache to store folder paths to reduce API calls
    page_token = None
    page_count = 0
    total_files_found = 0
    try:
        while True:
            page_count += 1
            # Call the Drive v3 API
            # The 'fields' parameter is updated to include 'parents' for path construction.
            response = service.files().list(
                q="trashed=false",  # Query to exclude files in the trash
                spaces='drive',
                fields='nextPageToken, files(id, name, mimeType, webViewLink, owners, permissions, parents)',
                pageToken=page_token,
                pageSize=1000 # Fetch up to 1000 files per page for efficiency
            ).execute()
            
            files_in_page = response.get('files', [])
            num_files_in_page = len(files_in_page)
            total_files_found += num_files_in_page
            
            # --- New logging statement ---
            print(f"  > Page {page_count}: Found {num_files_in_page} files. Total files so far: {total_files_found}.")


            for file in files_in_page:
                # --- Determine Ownership and Set Path Prefix ---
                owner_emails = [owner.get('emailAddress') for owner in file.get('owners', [])]
                owner_info = ", ".join(owner_emails)
                is_owner = user_email in owner_emails
                path_prefix = "/My Drive" if is_owner else "/Shared with me"

                # --- Get File Path ---
                file_path = path_prefix # Default path for files in the root
                if 'parents' in file and file.get('parents'):
                    path_parts = []
                    # A file can have multiple parents; we'll trace the first one.
                    parent_id = file.get('parents')[0]
                    
                    while parent_id:
                        if parent_id in path_cache:
                            # Use cached path if available
                            path_parts.append(path_cache[parent_id])
                            break
                        try:
                            parent_folder = service.files().get(fileId=parent_id, fields='name, parents').execute()
                            folder_name = parent_folder.get('name')
                            path_cache[parent_id] = folder_name # Cache the folder name
                            path_parts.append(folder_name)
                            parent_id = parent_folder.get('parents', [None])[0]
                        except HttpError:
                            path_parts.append("[Inaccessible Folder]")
                            break
                    
                    # Reverse the parts to get the correct order from root to file
                    file_path = f"{path_prefix}/" + "/".join(reversed(path_parts))

                # --- Get Permissions Info ---
                permissions_list = []
                if 'permissions' in file:
                    for p in file['permissions']:
                        if p.get('role') != 'owner':
                            email = p.get('emailAddress')
                            if email:
                                permissions_list.append(f"{email} ({p.get('role')})")
                            elif p.get('type') == 'anyone':
                                permissions_list.append(f"Anyone with link ({p.get('role')})")
                
                permissions_str = ", ".join(permissions_list) if permissions_list else 'Private (only owner)'

                # Append all collected data for the row
                files_data.append([
                    file.get('name', 'Untitled'),
                    file_path, # New column for the file path
                    file.get('webViewLink', ''),
                    file.get('mimeType', 'Unknown'),
                    owner_info,
                    permissions_str
                ])

            page_token = response.get('nextPageToken', None)
            if page_token is None:
                break
        
        print(f"\nSuccess! Found a total of {total_files_found} files across {page_count} pages.")
        return files_data

    except HttpError as error:
        print(f'An error occurred while fetching files: {error}')
        return None

def create_and_update_spreadsheet(service, data):
    """
    Creates a new Google Sheet and populates it with the collected file data.
    
    Args:
        service: An authorized Google Sheets API service object.
        data: A list of lists containing the file data to write.
    """
    try:
        # 1. Create a new spreadsheet
        spreadsheet_body = {
            'properties': {
                'title': 'Google Drive File Report'
            }
        }
        print("\nCreating a new Google Sheet named 'Google Drive File Report'...")
        spreadsheet = service.spreadsheets().create(body=spreadsheet_body, fields='spreadsheetId,spreadsheetUrl').execute()
        spreadsheet_id = spreadsheet.get('spreadsheetId')
        sheet_url = spreadsheet.get('spreadsheetUrl')
        print(f"Spreadsheet created successfully! You can access it at: {sheet_url}")

        # 2. Prepare the data with the new header and write it to the sheet
        header = [['File Name', 'File Path', 'Link to File', 'File Type', 'Owner(s)', 'Shared With (Role)']]
        body = {
            'values': header + data
        }
        
        print("Writing data to the sheet...")
        result = service.spreadsheets().values().update(
            spreadsheetId=spreadsheet_id,
            range='A1',
            valueInputOption='USER_ENTERED',
            body=body
        ).execute()
        
        print(f"{result.get('updatedCells')} cells updated. Report is ready!")

    except HttpError as error:
        print(f'An error occurred while creating the spreadsheet: {error}')

def main():
    """
    Main function to orchestrate the authentication, file fetching,
    and spreadsheet creation process.
    """
    creds = authenticate()
    drive_service = build('drive', 'v3', credentials=creds)
    sheets_service = build('sheets', 'v4', credentials=creds)

    # Get the authenticated user's email address to check for ownership
    print("Fetching user's email address...")
    about_info = drive_service.about().get(fields='user').execute()
    user_email = about_info['user']['emailAddress']
    print(f"Authenticated as: {user_email}\n")

    # Pass the user's email to the file fetching function
    file_list = get_drive_files(drive_service, user_email)

    if file_list:
        create_and_update_spreadsheet(sheets_service, file_list)

if __name__ == '__main__':
    main()
