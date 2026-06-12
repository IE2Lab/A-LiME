import os
import re
import json
from pathlib import Path
from PIL import Image
from dotenv import load_dotenv

# Import existing crawler and miner modules from A-LiME
from crawling.elsevier_download import elsevier_text_download, elsevier_image_download, get_figure_info
from libs.Preprocess import Preprocessing
from libs.caption.Caption_miner import CaptionMiner
from libs.result.Result_miner import ResultMiner
from libs.experimental.Experimental_miner import All_ExperimentalMiner
from libs.merge.Cell_merge import Merge

def run_download_and_extraction(doi, elsevier_api_key, openai_api_key):
    """
    Downloads a single paper (XML and associated figures) from Elsevier using the API,
    preprocesses the extracted elements, and runs the A-LiME data extraction pipeline.
    """
    # 1. Setup target directory names (matches the default A-LiME expectations)
    xml_dir = Path('./elsevier_LMB_xml')
    image_dir = Path('./elsevier_LMB_image')
    
    xml_dir.mkdir(exist_ok=True, parents=True)
    image_dir.mkdir(exist_ok=True, parents=True)
    
    # Safe filename string for DOI
    doi_safe = doi.replace("/", "_")
    xml_path = xml_dir / f"{doi_safe}.xml"
    paper_image_dir = image_dir / doi_safe
    paper_image_dir.mkdir(exist_ok=True, parents=True)
    
    print(f"[1/5] Downloading XML for DOI: {doi} ...")
    try:
        elsevier_text_download(elsevier_api_key, doi, output=str(xml_path))
        print(f"-> Saved XML successfully: {xml_path}")
    except Exception as e:
        print(f"Error downloading XML: {e}")
        return

    print(f"[2/5] Parsing figure info and downloading images ...")
    figures = get_figure_info(str(xml_path))
    print(f"-> Found {len(figures)} figures to process.")
    
    # Save the original metadata file
    with open(paper_image_dir / 'metadata.json', 'w') as f:
        json.dump(figures, f, indent=4)
        
    captions = []
    for figure in figures:
        ref = figure['locator']
        label = figure['label']
        caption_text = figure['caption']
        
        # Resolve file format suffix
        mimetype = 'gif'
        if figure['mimetype']:
            mimetype = figure['mimetype'][0].split('/')[-1]
            
        temp_img_path = paper_image_dir / f"{ref}.{mimetype}"
        
        print(f"   Downloading image {label} ({ref}) ...")
        try:
            elsevier_image_download(
                api_key=elsevier_api_key,
                DOI=doi,
                ref=ref,
                output=str(temp_img_path),
                file_format=mimetype,
                quality=figure['quality']
            )
        except Exception as e:
            print(f"   Warning: Could not download image {ref}: {e}")
            continue

        # Determine Figure index to rename the file matching Preprocess's expectations
        numbers_from_label = re.findall(r'\d+', label)
        index = ''.join(numbers_from_label)
        if not index:
            match = re.search(r'(\d+)', ref)
            if match:
                index = match.group(0)
                
        if index:
            final_img_path = paper_image_dir / f"Figure{index}.png"
            if temp_img_path.exists():
                try:
                    # Convert to standard PNG and save
                    with Image.open(temp_img_path) as img:
                        img.convert('RGBA').save(final_img_path, 'PNG')
                    temp_img_path.unlink()  # Clean up temp format file
                except Exception as e:
                    print(f"   Warning: Failed converting {ref} to PNG: {e}")

        captions.append({
            'label': label,
            'caption': caption_text
        })
        
    # Save captions.json required by the Preprocessing class
    with open(paper_image_dir / 'captions.json', 'w') as f:
        json.dump(captions, f, indent=4)
    print("-> Successfully prepared captions.json and figure images.")

    print(f"[3/5] Preprocessing paper text and tables ...")
    pp = Preprocessing(str(xml_path))
    print(f"-> Extracted Title: {pp.metadata.get('title', 'N/A')}")
    print(f"-> Total paragraphs parsed: {len(pp.texts)}")

    print(f"[4/5] Running CaptionMiner and ResultMiner ...")
    # Step 4a: Run CaptionMiner to find the target figure indices
    cm = CaptionMiner(pp.caption, openai_api_key)
    if cm.cycle_figure_index is None or not cm.index:
        print("CaptionMiner: No target figures/graphs were found to mine in this paper. Terminating.")
        return
        
    # Step 4b: Run ResultMiner to extract battery property data
    rm = ResultMiner(cm.index, pp.caption, pp.texts, openai_api_key=openai_api_key)
    print("-> ResultMiner complete.")

    print(f"[5/5] Extracting experimental details and merging ...")
    if pp.experimental_texts is None:
        print("-> No experimental sections detected. Returning basic summaries.")
        result = rm.caption_result_summary
    else:
        # Step 4c: Mine experimental parameters
        em = All_ExperimentalMiner(pp.experimental_texts, rm.caption_result_summary, openai_api_key=openai_api_key)
        
        if not em.material and not em.measurement:
            print("-> No details matched in experimental sections. Returning basic summaries.")
            result = rm.caption_result_summary
        else:
            # Step 4d: Merge battery properties and experimental conditions
            mg = Merge(em.cell_summary, em.summary_dict)
            result = mg.merge_summary
            
    print("\n================= EXTRACTED A-LiME DATA =================\n")
    print(json.dumps(result, indent=4, ensure_ascii=False))
    print("\n=========================================================\n")

    # Save the final extracted data to a JSON file
    output_json_path = paper_image_dir / "extracted_data.json"
    with open(output_json_path, 'w', encoding='utf-8') as f:
        json.dump(result, f, indent=4, ensure_ascii=False)
    print(f"-> Extracted data successfully saved to: {output_json_path}\n")


if __name__ == "__main__":
    # Load environment variables from .env file
    load_dotenv()
    
    ELSEVIER_API_KEY = os.getenv("ELSEVIER_API_KEY")
    OPENAI_API_KEY = os.getenv("OPENAI_API_KEY")
    
    # Example DOI of an open-access paper published with Elsevier
    # SAMPLE_DOI = "10.1016/j.joule.2025.101823" ## 0 figures found!
    SAMPLE_DOI = "10.1016/j.ensm.2025.104271" ## 0 figures found!
    # SAMPLE_DOI = "10.1016/j.jpowsour.2014.08.011" ## works but no cycling images
    # SAMPLE_DOI = "10.1016/j.egyr.2023.01.121" ## works but no cycling images
    # SAMPLE_DOI = "10.1016/j.ensm.2025.104848" ## works but no cycling images

    if not ELSEVIER_API_KEY or not OPENAI_API_KEY:
        print("Please ensure ELSEVIER_API_KEY and OPENAI_API_KEY are configured in your .env file.")
    else:
        run_download_and_extraction(SAMPLE_DOI, ELSEVIER_API_KEY, OPENAI_API_KEY)
