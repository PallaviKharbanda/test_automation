## Setup

```bash
python -m venv .venv
.venv\Scripts\activate   # Windows PowerShell: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
playwright install
```
## Validate a live Forsta survey

 python main.py --spec "input/sample_spec.xlsx" --survey-url "https://survey.consumerreports.org/wix/1/p867133322471.aspx?sc=RG&__userid=08324108_V0Q77pdLP0AIeJztqdZTEdO7bDX8sy&l=9" --mode persona --personas personas.json 

 python main_seed.py --spec "input/sample_spec_1.xlsx" --survey-url "https://survey.consumerreports.org/wix/1/p867133322471.aspx?sc=RG&__userid=08324108_V0Q77pdLP0AIeJztqdZTEdO7bDX8sy&l=9" --mode explore --headed --explore-all-paths

 python main.py --spec "input/sample_spec.xlsx" --survey-url "https://survey.consumerreports.org/wix/1/p867133322471.aspx?sc=RG&__userid=08324108_V0Q77pdLP0AIeJztqdZTEdO7bDX8sy&l=9" --mode explore --headed --max-experiment=10 --max-depth=10

python main.py --spec "input/sample_spec_1.xlsx" --survey-url "https://survey.consumerreports.org/wix/1/p867133322471.aspx?sc=RG&__userid=08324108_V0Q77pdLP0AIeJztqdZTEdO7bDX8sy&l=9" --mode explore --headed --explore-all-paths --seed-file "seed.json"


