from neo4j import GraphDatabase
import pandas as pd

URI = "bolt://localhost:7687"
username = "neo4j"
password = "@BADxEJJ2005#"

driver = GraphDatabase.driver(URI, auth=(username, password))

# A helper to clean dictionary values to remove ANY "NONE", "EMPTY"
def clean_props(course_data):
    clean_properties = {}
    code = None
    title = None
    
    for key, value in course_data.items():
        if pd.isna(value):
            continue
        val_str = str(value).strip().upper()
        if val_str not in ["NONE", "EMPTY"]:
            clean_properties[key] = value
            if key == "Course Code":
                code = str(value).strip()
            if key == "Course Title":
                title = str(value).strip()
                
    if code:
        if title:
            clean_properties["name"] = f"{code} - {title}"
        else:
            clean_properties["name"] = code
        clean_properties["Course Code"] = code # Keep for relationship matching
        
    return clean_properties

def build_graph():
    with driver.session() as session:
        # 1. Clear existing graph to avoid duplicates on rebuilds
        print("Clearing the existing graph...")
        session.run("MATCH (n) DETACH DELETE n")
        
        # 2. CREATE START node
        session.run("MERGE (b:BSCS {name: 'BSCS'})")

        categories = ["GenEd", "ComputerScience", "Mathematics", "ScienceEngineering", "Electives", "Minor"]
        
        # 3. Create Main Category nodes connected to BSCS
        # To get different colors, they need distinct LABELS instead of just properties
        for cat in categories:
            query = f"""
            MATCH (b:BSCS {{name: 'BSCS'}})
            MERGE (c:{cat} {{name: $cat_name}})
            MERGE (b)-[:HAS_CATEGORY]->(c)
            """
            session.run(query, cat_name=cat)
            
        def process_flat_category(filename, label):
            try:
                df = pd.read_excel(filename)
                for record in df.to_dict('records'):
                    props = clean_props(record)
                    query = f"""
                    MATCH (c:{label} {{name: $label_name}})
                    CREATE (n:Course $props)
                    MERGE (c)-[:CONTAINS]->(n)
                    """
                    session.run(query, label_name=label, props=props)
            except Exception as e:
                print(f"Error processing {filename}: {e}")

        # 4. Process straightforward categories
        print("Processing basic categories...")
        process_flat_category("Mathematics.xlsx", "Mathematics")
        process_flat_category("ScienceEngineering.xlsx", "ScienceEngineering")
        process_flat_category("Elective.xlsx", "Electives") 
        
        # 5. Process GenEd (Handle dynamic subcategories like Social Science)
        print("Processing GenEd...")
        try:
            df = pd.read_excel("GenEd.xlsx")
            for record in df.to_dict('records'):
                cat_val = record.get("Category", "GenEd")
                
                # Parse "GenEd_SocialSciences" into "SocialSciences"
                sub_label = cat_val.replace("GenEd_", "") if str(cat_val).startswith("GenEd_") else "GeneralGenEd"
                sub_label = sub_label.replace("&", "And").replace(" ", "")
                
                # Create Sub-category node
                query = f"""
                MATCH (gen:GenEd {{name: 'GenEd'}})
                MERGE (sub:{sub_label} {{name: $sub_name}})
                MERGE (gen)-[:CONTAINS]->(sub)
                """
                session.run(query, sub_name=sub_label)
                
                props = clean_props(record)
                query_course = f"""
                MATCH (sub:{sub_label} {{name: $sub_name}})
                CREATE (n:Course $props)
                MERGE (sub)-[:CONTAINS]->(n)
                """
                session.run(query_course, sub_name=sub_label, props=props)
        except Exception as e:
            print(f"Error processing GenEd.xlsx: {e}")

        # 6. Process Computer Science Core
        print("Processing Computer Science...")
        try:
            df = pd.read_excel("ComputerScience.xlsx")
            # Connect Required, ComputingElective, and Specializations groups
            session.run("MATCH (cs:ComputerScience {name: 'ComputerScience'}) MERGE (req:Required {name: 'Required', root: 'CS'}) MERGE (cs)-[:CONTAINS]->(req)")
            session.run("MATCH (cs:ComputerScience {name: 'ComputerScience'}) MERGE (ce:ComputingElective {name: 'ComputingElective', root: 'CS'}) MERGE (cs)-[:CONTAINS]->(ce)")
            session.run("MATCH (cs:ComputerScience {name: 'ComputerScience'}) MERGE (sp:Specializations {name: 'Specializations'}) MERGE (cs)-[:CONTAINS]->(sp)")
            
            for record in df.to_dict('records'):
                cat_val = str(record.get("Category", "")).lower()
                props = clean_props(record)
                
                if cat_val == "required":
                    session.run("MATCH (req:Required {name: 'Required', root: 'CS'}) CREATE (n:RequiredCourse $props) MERGE (req)-[:CONTAINS]->(n)", props=props)
                elif "elective" in cat_val: # "computing elective"
                    session.run("MATCH (ce:ComputingElective {name: 'ComputingElective', root: 'CS'}) CREATE (n:ElectiveCourse $props) MERGE (ce)-[:CONTAINS]->(n)", props=props)
        except Exception as e:
             print(f"Error processing ComputerScience.xlsx: {e}")
             
        # 7. Process Specializations Nodes and link to the specializations root
        print("Processing Specializations...")
        spec_files = {
            "SE.xlsx": ("SoftwareEngineering", "Software Engineering"),
            "AI.xlsx": ("ArtificialIntelligence", "Artificial Intelligence"),
            "ACS.xlsx": ("AppliedComputerScience", "Applied Computer Science"),
            "BDA.xlsx": ("BigDataAnalytics", "Big Data Analytics"),
            "CSys.xlsx": ("ComputerSystems", "Computer Systems")
        }
        
        for file_name, (spec_label, spec_name) in spec_files.items():
            try:
                df = pd.read_excel(file_name)
                # Link specialization group to root Specializations node
                session.run(f"MATCH (sp:Specializations {{name: 'Specializations'}}) MERGE (s:{spec_label} {{name: $sname}}) MERGE (sp)-[:CONTAINS]->(s)", sname=spec_name)
                
                for record in df.to_dict('records'):
                    cat_val = str(record.get("Category", "")).lower()
                    props = clean_props(record)
                    
                    if "required" in cat_val:
                         session.run(f"MATCH (s:{spec_label} {{name: $sname}}) CREATE (n:RequiredCourse $props) MERGE (s)-[:CONTAINS]->(n)", sname=spec_name, props=props)
                    else: # Assuming "Optional" maps to Elective
                         session.run(f"MATCH (s:{spec_label} {{name: $sname}}) CREATE (n:OptionalCourse $props) MERGE (s)-[:CONTAINS]->(n)", sname=spec_name, props=props)
            except Exception as e:
                 print(f"Error processing {file_name}: {e}")

        # 8. Process Minor Categories (Strictly drop existing properties and only use 'name')
        print("Processing Minors...")
        try:
            df = pd.read_excel("Minor.xlsx")
            minor_nodes = [
                ("BusinessAdministration", "Business Administration"),
                ("GeneralEngineering", "General Engineering"),
                ("CommunicationStudies", "Communication Studies")
            ]
            
            for m_label, m_name in minor_nodes:
                session.run(f"MATCH (m:Minor {{name: 'Minor'}}) MERGE (mn:{m_label} {{name: $mname}}) MERGE (m)-[:CONTAINS]->(mn)", mname=m_name)
                
                for record in df.to_dict('records'):
                    # The prompt enforces courses have NO properties except 'name' for minors.
                    course_code = str(record.get("Course Code")).strip()
                    if course_code and course_code.upper() != "NAN":
                        session.run(f"MATCH (mn:{m_label} {{name: $mname}}) CREATE (n:Course {{name: $cname}}) MERGE (mn)-[:CONTAINS]->(n)", mname=m_name, cname=course_code)
        except Exception as e:
            print(f"Error processing Minor.xlsx: {e}")
            
        # 9. Establish prerequisite relationships
        print("Establishing prerequisite relationships...")
        query_prereqs = """
        MATCH (c1)
        WHERE c1.Prerequisites IS NOT NULL
        WITH c1, split(c1.Prerequisites, ',') as prereq_list
        UNWIND prereq_list as prereq
        WITH c1, trim(prereq) as prereq_trimmed
        MATCH (c2)
        WHERE c2.`Course Code` = prereq_trimmed
        MERGE (c2)-[:PREREQUISITE_OF]->(c1)
        """
        try:
            session.run(query_prereqs)
        except Exception as e:
            print(f"Error establishing prerequisites: {e}")

    print("Graph built successfully!")

if __name__ == "__main__":
    build_graph()
    driver.close()