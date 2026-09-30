import os
import pandas as pd
from copy import deepcopy
from re import X
from ase.io import read
from libs.in_lammps import in_lammps_format


def dict2mol(
    components_input: dict,
    csv_path: str,
    N_total: int = None,
    Li_total: int = None,
    scale=1.1,
    ratio_basis: str = "volume_ratio",
):
    """
    통합 함수 (N_total 또는 Li_total 기준 자동 계산):
    - CSV로부터 구성 정보 읽기
    - components_input: {"Li": 1.0, "DMC": 0.5, ...}
    - N_total: solvent 전체 개수 기준 (선택)
    - Li_total: Li 원자 개수 기준 (선택)
    - scale: 박스 여유 비율
    - ratio_basis: volume_ratio | mass_ratio | mole_ratio
    """


    assert (N_total is None) != (Li_total is None), "Either N_total or Li_total must be provided, not both."

    AVOGADRO = 6.02214076e23
    csv_path = os.path.abspath(csv_path)
    base_dir = os.path.dirname(os.path.dirname(csv_path))
    molecules_dir = os.path.join(base_dir, "molecules")
    df = pd.read_csv(csv_path)

    # Build full_properties
    full_properties = {}
    for _, row in df.iterrows():
        
        if row["formula"] not in components_input.keys():
            continue
        
        full_properties[row["formula"]] = {
            "type": row["type"],
            "mw": row["mw"],
            "cid": row["cid"],
            "xyz": os.path.join(molecules_dir, f"{row['formula']}.xyz"),
        }
        if row["type"] == "solvent" and not pd.isna(row["density"]):
            full_properties[row["formula"]]["density"] = row["density"]

    # Preprocess
    components = deepcopy(full_properties)
    solvents, salts = {}, {}
    for name, val in components_input.items():
        comp = components[name]
        if comp["type"] == "solvent":
            comp["input_ratio"] = val
            solvents[name] = comp
        elif comp["type"] == "salt":
            comp["M"] = val
            salts[name] = comp

    total_input_ratio = sum(s["input_ratio"] for s in solvents.values())
    for s in solvents.values():
        s["ratio"] = s["input_ratio"] / total_input_ratio

    def get_ratio_weight(solvent):
        if ratio_basis == "mass_ratio":
            return solvent["ratio"] / solvent["mw"]
        if ratio_basis == "mole_ratio":
            return solvent["ratio"]
        return solvent["ratio"] * solvent["density"] / solvent["mw"]

    if N_total is not None:
        # -- N_total 기반 계산 --
        weights = {n: get_ratio_weight(s) for n, s in solvents.items()}
        total_weight = sum(weights.values())
        for name, s in solvents.items():
            s["count"] = round(N_total * weights[name] / total_weight)

        # 부피 계산 (L)
        V_cm3 = sum((s["mw"] / AVOGADRO * s["count"]) / s["density"] for s in solvents.values())
        V_L = V_cm3 / 1000

        for name, s in salts.items():
            n_mol = s["M"] * V_L
            s["count"] = round(n_mol * AVOGADRO)

    elif Li_total is not None:
        # -- Li_total 기반 계산 --
        Li_M = salts["Li"]["M"]
        V_L = Li_total / (AVOGADRO * Li_M)
        V_cm3 = V_L * 1000

        weights = {n: get_ratio_weight(s) for n, s in solvents.items()}
        total_weight = sum(weights.values())

        dummy_total = 1000
        dummy_counts = {n: dummy_total * w / total_weight for n, w in weights.items()}
        dummy_volume = sum(
            (s["mw"] / AVOGADRO * dummy_counts[n]) / s["density"]
            for n, s in solvents.items()
        )

        scale_factor = V_cm3 / dummy_volume
        for name, s in solvents.items():
            s["count"] = round(scale_factor * dummy_counts[name])
        for name, s in salts.items():
            n_mol = s["M"] * V_L
            s["count"] = round(n_mol * AVOGADRO)

    # 박스 크기 계산 (Å)
    V_A3 = V_cm3 * 1e24
    box_length = (V_A3 ** (1 / 3)) * scale

    components.update(solvents)
    components.update(salts)
    return components, box_length


def write_packmol_input(components, box_size=40.0, filename="packmol.inp", output="system.xyz"):
    with open(filename,"w") as f:
        f.write("tolerance 2.0\nfiletype xyz\n")
        f.write(f"output {output}\n\n")
        for name,c in components.items():
            print(name)
            if c['count'] == 0:
                continue
            f.write(f"structure {c['xyz']}\n")
            f.write(f"  number {c['count']}\n")
            f.write(f"  inside box 0. 0. 0. {box_size} {box_size} {box_size}\n")
            f.write("end structure\n\n")
    print(f"[INFO] Packmol input written: {filename}")
    
def run_packmol(input_file="packmol.inp"):
    ret = os.system(f"packmol < {input_file}")
    if ret != 0:
        raise RuntimeError("Packmol execution failed")
    print("[INFO] Packmol executed successfully")
        
   

def xyz2lammps(xyz_file, molecules, output_file=None):
    """
    XYZ -> LAMMPS data 변환
    molecules: [(name, count, mol_xyz_file), ...]
               예: [("Li", 1, "./molecules/Li.xyz"), ("FSI", 1, "./molecules/FSI.xyz"), ...]
    """
    if output_file is None:
        output_file = xyz_file.replace('.xyz', '.data')

    atoms = read(xyz_file)
    positions = atoms.get_positions()
    symbols = atoms.get_chemical_symbols()

    # 고유 심볼 매핑
    unique_symbols = list(set(symbols))
    symbol_to_type = {symbol: i+1 for i, symbol in enumerate(unique_symbols)}

    # 질량 정의
    masses = {
        'H': 1.008, 'Li': 6.941, 'C': 12.011, 'N': 14.007,
        'O': 15.9994, 'F': 18.998, 'P': 30.974, 'S': 32.065,
        'Cl': 35.453, 'Br': 79.904, 'I': 126.904
    }

    # 박스 계산
    pos = positions
    xlo, xhi = pos[:, 0].min()-0.1, pos[:, 0].max()+0.1
    ylo, yhi = pos[:, 1].min()-0.1, pos[:, 1].max()+0.1
    zlo, zhi = pos[:, 2].min()-0.1, pos[:, 2].max()+0.1

    # 각 분자의 원자 수 확인 + charge 불러오기
    mol_info = []
    for name, count, mol_xyz in molecules:
        mol_atoms = read(mol_xyz)
        n_atoms = len(mol_atoms)        
        mol_info.append((name, count, n_atoms))

    # Atoms 섹션 출력
    with open(output_file, 'w') as f:
        f.write("LAMMPS data generated by ASE + charge files\n\n")
        f.write(f"{len(atoms)} atoms\n")
        f.write(f"{len(unique_symbols)} atom types\n\n")
        f.write(f"{xlo:.4f} {xhi:.4f} xlo xhi\n")
        f.write(f"{ylo:.4f} {yhi:.4f} ylo yhi\n")
        f.write(f"{zlo:.4f} {zhi:.4f} zlo zhi\n\n")

        # Masses
        f.write("Masses\n\n")
        for sym in unique_symbols:
            f.write(f"{symbol_to_type[sym]} {masses.get(sym,1.0):.4f} # {sym}\n")
        f.write("\n")

        # Atoms
        f.write("Atoms\n\n")

        atom_id = 1
        mol_id = 1
        pos_idx = 0

        for index, (name, count, n_atoms) in enumerate(mol_info):
            for c in range(count):
                for i in range(n_atoms):
                    sym = symbols[pos_idx]
                    atom_type = symbol_to_type[sym]
                    x, y, z = positions[pos_idx]
                    
                    
                    if index == 0 and i == 0:
                        q = 0.01
                    elif index == 1 and i == 1:
                        q = -0.01
                    else:
                        q = 0.0

                    f.write(f"{atom_id} {mol_id} {atom_type} {q:.6f} {x:.6f} {y:.6f} {z:.6f} # {sym}\n")

                    atom_id += 1
                    pos_idx += 1
                mol_id += 1

    print(f"[INFO] 변환 완료: {output_file}")
    return output_file

def parse_packmol_input(packmol_inp):
    """
    packmol.inp 파일에서 (이름, 개수, xyz 경로) 리스트 추출
    """
    molecules = []
    with open(packmol_inp, "r") as f:
        lines = f.readlines()

    current_file = None
    current_number = None
    for line in lines:
        line = line.strip()
        if line.startswith("structure"):
            current_file = line.split()[1]  # 예: ./molecules/Li.xyz
        elif line.startswith("number"):
            current_number = int(line.split()[1])
        elif line.startswith("end structure"):
            if current_file and current_number:
                name = os.path.splitext(os.path.basename(current_file))[0]
                molecules.append((name, current_number, current_file))
            current_file, current_number = None, None
    return molecules

def write_in_lammps(file_path, system_name, model_path, atom_type, npt_step, nvt_step, Li_type):
        with open(f"{file_path}", "w") as f:
            f.write(in_lammps_format.format(system_name=system_name, model_path=model_path, atom_type=atom_type, npt_step=npt_step, nvt_step=nvt_step, Li_type=Li_type))

def get_atom_type(lammps_data_file):
    atom_type = []
    with open(lammps_data_file, "r") as f:
        lines = f.readlines()
                
        #Masses 라는 줄 다음 공백 부터 Atoms 라는 줄 위의 공백 전 까지 각각 split 해서 atom_type 리스트에 추가
        for index, line in enumerate(lines):
            if line.startswith("Masses"):
                start_index = index+1
            if line.startswith("Atoms"):
                end_index = index
                break
                
        for line in lines[start_index+1:end_index-1]:
            atom_type.append(line.split()[3])
        
    return atom_type
    
