from pdf2image import convert_from_path
from openai import OpenAI
import pandas as pd
import base64
from io import BytesIO
import json
import re
import os


pdf_path = r"C:\Academic files\important files\BSCSC_Course-Sequence_Catalog 2023-2025_Dec_2023.pdf"

images = convert_from_path(
    pdf_path,
    poppler_path=r"c:\Academic files\intro to Big Data\projects\CSC3331_Project\poppler\poppler-24.08.0\Library\bin"
)

print("PDF converted to images ✔")
# Set your OpenAI API key as an environment variable: OPENAI_API_KEY
client = OpenAI(api_key=os.environ.get("OPENAI_API_KEY"))


def image_to_base64(img):
    buffer = BytesIO()
    img.save(buffer, format="PNG")
    return base64.b64encode(buffer.getvalue()).decode()


all_courses = []


for i, img in enumerate(images):

    print(f"Processing page {i+1}/{len(images)}")

    base64_img = image_to_base64(img)

    prompt_text = """
Extract ALL courses from this image.

Return ONLY a valid JSON array. Each object must contain:
- Course Code
- Course Title
- Credits (or NONE)
- Prerequisites (list of course codes OR NONE)
- Group (one of: Mathematics, ComputerScience, ScienceEngineering, GenEd, Elective, ACS, AI, BDA, CSys, SE, Minor)
- Category (based strictly on the visual and logical rules below)

CRITICAL RULE 1: CALCULATING CREDITS
Extract credits strictly based on the course code. The credit value is ALWAYS the second digit of the 4-digit course number (e.g., "CSC 4327" -> "3").

CRITICAL RULE 2: TRACING PREREQUISITES - TURN-BY-TURN NAVIGATION
Visually isolate each box and trace EVERY solid line pointing INTO it BACKWARDS to its origin.
- COLOR IS CRITICAL: The lines are color-coded. You must NEVER jump between lines of different colors. 
- The Internship/Capstone Path: Start at EGR 4300 and EGR 4402. Trace the green line attached to them backwards. Follow it down the FAR RIGHT margin of the page, then across the bottom left. Do NOT lose this line. It leads directly to ENG 2303 and FRN 3210. 
- Avoid Green-Line Confusion: Do NOT accidentally assign "FYE 1101" as a prerequisite to the EGR courses. The green line from FYE 1101 ONLY points into the Art Appreciation box. It does not connect to the EGR courses.
- The Engineering Economics Path: Trace the specific line pointing into EGR 2302 backwards to its true origin box in the Mathematics section.
- Conditional Arrows: If an arrow has text specifying it only applies to certain courses, ONLY assign that prerequisite to those specific course codes.

CRITICAL RULE 3: HANDLING GENED BLOCKS & PAGE 3 NOTES
- When reading Flowchart Container Boxes (e.g., "Art Appreciation & Creation"): Unpack the box and create a separate JSON object for EVERY course code inside it. Use the box title as the Course Title for all of them.
- When reading Page 3 Text Notes: Extract these courses as well. Use the specific names in quotes as the "Course Title" (e.g., "Music & Vocal Performance"). 

CRITICAL RULE 4: CATEGORY FORMATTING (GENED, ELECTIVES, SPECIALIZATIONS)
- GenEd Blocks: Format as "GenEd_<BlockTitle>" (e.g., "GenEd_SocialSciences"). If standalone, use "GenEd".
- Computing Elective: YELLOW/GOLD rounded rectangle -> Group = "ComputerScience", Category = "Computing elective".
- Free Elective: WHITE rectangle with RED border -> Category = "Elective".
- Specialization Placeholders: PURPLE rounded rectangle with ORANGE GLOW -> Group = "ComputerScience", Category = "Specialization".

CRITICAL RULE 5: PAGE 2 SPECIALIZATION TABLES (REQUIRED VS OPTIONAL)
- Assign Group based on the specialization box the course is in: ACS, AI, BDA, CSys, or SE.
- Under the "Required" section -> Category = "Required".
- Under the "Electives" section -> Category = "Optional".
- Extract arrows strictly from the "Prerequisites" column.

CRITICAL RULE 6: GENERAL CATEGORY RULES
- Mathematics Group -> Category = "Mathematics"
- Science/Engineering Group -> Category = "Science" OR "Engineering"
- Core CS Courses -> Category = "Required"

Rules:
- Fix OCR mistakes.
- One course per JSON object.
- NO explanations, output ONLY valid JSON.
"""

    response = client.chat.completions.create(
        model="gpt-5.4",
        messages=[
            {
                "role": "user",
                "content": [
                    {"type": "text", "text": prompt_text},
                    {
                        "type": "image_url",
                        "image_url": {
                            "url": f"data:image/png;base64,{base64_img}"
                        }
                    }
                ]
            }
        ]
    )

    content = response.choices[0].message.content

    # -----------------------------
    # CLEAN JSON OUTPUT
    # -----------------------------
    content = content.replace("```json", "").replace("```", "")

    match = re.search(r"\[.*\]", content, re.DOTALL)
    if match:
        try:
            page_data = json.loads(match.group())
            all_courses.extend(page_data)
        except:
            print(f"⚠️ JSON error on page {i+1}")


# -----------------------------
# 6. DATAFRAME & CLEANUP
# -----------------------------
df = pd.DataFrame(all_courses)

# 1. Replace "NONE" strings with actual missing values
df.replace("NONE", pd.NA, inplace=True)

# 2. Helper function to fix the ugly prerequisites lists
def combine_prereqs(series):
    prereqs = series.dropna().tolist()
    flat_list = []
    for p in prereqs:
        # If it's a list, extract the items
        if isinstance(p, list):
            flat_list.extend(p)
        # If it's a string (that isn't "NONE"), add it
        elif isinstance(p, str):
            # Clean up AI strings that might accidentally include brackets
            cleaned = p.replace('[', '').replace(']', '').replace("'", "").replace('"', '')
            flat_list.append(cleaned.strip())
            
    unique_prereqs = list(set(flat_list))
    # Join them nicely with a comma so Excel looks clean!
    return ", ".join(unique_prereqs) if unique_prereqs else pd.NA

# 3. Helper function to get the BEST title (prioritize Page 3 notes)
def get_best_title(series):
    titles = series.dropna().tolist()
    if not titles:
        return pd.NA
    # Because Page 3 is processed last, the most specific title is usually at the end of the list
    return titles[-1]

# 4. Extract global course information (Title, Credits, Prereqs) across all instances
course_info = df.groupby('Course Code', as_index=False).agg({
    'Course Title': get_best_title, # <--- This fixes the GenEd titles!
    'Credits': 'last',
    'Prerequisites': combine_prereqs # <--- This fixes the ugly brackets!
})

# Extract every unique role (Group and Category) a course plays
course_roles = df[['Course Code', 'Group', 'Category']].drop_duplicates()

# Merge them back together so a course can belong to multiple groups!
df = pd.merge(course_roles, course_info, on='Course Code', how='left')

# 5. Clean up Junk Rows (Remove anything with "0000" or where Title == Code)
# This gets rid of "ARA 0000" and other margin notes
df = df[~df['Course Code'].str.contains("0000", na=False)]

# 6. Put "NONE" back for the final Excel output
df.fillna("NONE", inplace=True)
# ---------------------------------------

print("Total unique courses extracted:", len(df))
# -----------------------------
# 7. GROUPING
# -----------------------------
groups = {
    "Mathematics": [],
    "ComputerScience": [],
    "ScienceEngineering": [],
    "GenEd": [],
    "Elective": [],
    "ACS": [],
    "AI": [],
    "BDA": [],
    "CSys": [],
    "SE": [],
    "Minor": []
}

for _, row in df.iterrows():
    group = row.get("Group", "Unknown")

    # Do not add placeholders from Page 1 to Elective group
    if group == "Elective":
        continue

    if group in groups:
        groups[group].append(row)
        
    # Use specialization electives for the Elective group
    cat = str(row.get("Category", ""))
    if "Optional" in cat and group in ["ACS", "AI", "BDA", "CSys", "SE"]:
        elective_row = row.copy()
        elective_row["Category"] = "elective"
        groups["Elective"].append(elective_row)

# Convert lists to DataFrames and Enforce Columns
req_columns = ['Course Code', 'Course Title', 'Course Credits', 'Prerequisites', 'Category']

for key in groups:
    df_group = pd.DataFrame(groups[key])
    if not df_group.empty:
        if key == "Elective":
            df_group = df_group.drop_duplicates(subset=["Course Code"])
            
        # Rename 'Credits' to 'Course Credits' if present
        if 'Credits' in df_group.columns:
            df_group.rename(columns={'Credits': 'Course Credits'}, inplace=True)
            
        # Ensure all required columns exist
        for col in req_columns:
            if col not in df_group.columns:
                df_group[col] = "NONE"
                
        # Keep only required columns and reorder
        df_group = df_group[req_columns]
        df_group.fillna("NONE", inplace=True)
        
    groups[key] = df_group

# -----------------------------
# 8. EXPORT FILES
# -----------------------------

# Mathematics
groups["Mathematics"].to_excel("Mathematics.xlsx", index=False)

# Computer Science
groups["ComputerScience"].to_excel("ComputerScience.xlsx", index=False)

# Science & Engineering
groups["ScienceEngineering"].to_excel("ScienceEngineering.xlsx", index=False)

# GenEd
groups["GenEd"].to_excel("GenEd.xlsx", index=False)

# Electives
groups["Elective"].to_excel("Elective.xlsx", index=False)

# Specializations
groups["ACS"].to_excel("ACS.xlsx", index=False)
groups["AI"].to_excel("AI.xlsx", index=False)
groups["BDA"].to_excel("BDA.xlsx", index=False)
groups["CSys"].to_excel("CSys.xlsx", index=False)
groups["SE"].to_excel("SE.xlsx", index=False)

# -----------------------------
# 9. MINOR (FIXED STRUCTURE)
# -----------------------------
minor_data = [
    {
        "Course Code": f"course{i}",
        "Course Title": "EMPTY",
        "Course Credits": "NONE",
        "Prerequisites": "EMPTY",
        "Category": "Minor"
    }
    for i in range(1, 6)
]

pd.DataFrame(minor_data).to_excel("Minor.xlsx", index=False)


df.to_excel("All_Courses_Combined.xlsx", index=False)

print("DONE ✔ ALL FILES GENERATED")
