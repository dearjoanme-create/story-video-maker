"""圖片服務接口。

每個圖片服務（Google、未來的其他公司）都是一個模組，提供一個 Provider 類別，
實作 base.ImageProvider 定義的方法。字幕、場景、合成程式只透過這個接口呼叫，
所以更換或新增圖片服務時，不需要修改其他程式。

新增其他公司的步驟：
1. 在這個資料夾新增一個模組（例如 openai_official.py），寫一個 Provider 類別。
2. 在 settings\\models.json 的 image_providers 登記，並在 image 清單加入它的模型。
"""
import importlib

from common import UserError, get_api_key, models_catalog


def get_provider(name):
    providers = models_catalog().get("image_providers", {})
    info = providers.get(name)
    if not info or not isinstance(info, dict):
        raise UserError(f"不認識的圖片服務「{name}」，請檢查 settings\\models.json。")
    if not info.get("implemented"):
        raise UserError(f"圖片服務「{name}」已預留接口，但還沒有實作，目前請改用 Google（gemini）模型。")
    key = get_api_key(info.get("api_key_env"))
    if not key:
        raise UserError(f"尚未設定 {info.get('api_key_env')}。請在畫面上用右上角「設定」。")
    mod = importlib.import_module(f"image_providers.{info['module']}")
    return mod.Provider(api_key=key)
