from pathlib import Path
import torch

from tokenizer import CharTokenizer, malumotni_tayyorlash, matn_yuklash


def main() -> None:
    """Loyihani ishga tushirish uchun asosiy kirish nuqtasi."""
    # 1. Muhit va hisoblash qurilmasini tekshiramiz
    qurilma = "cuda" if torch.cuda.is_available() else "cpu"
    print(f"PyTorch versiyasi: {torch.__version__} | Qurilma: {qurilma}")

    # 2. Ma'lumot faylini loyiha papkasidan yuklaymiz
    data_yoli = Path(__file__).parent / "data.txt"
    matn = matn_yuklash(str(data_yoli))

    # 3. Belgi darajasidagi tokenizerni yaratamiz
    tokenizer = CharTokenizer(matn)
    print(f"Matn uzunligi: {len(matn)} belgi | Lug'at hajmi: {tokenizer.vocab_size}")

    # Lug'atdagi dastlabki 15 ta belgi va ularning indeksini (ID sini) ko'rsatamiz
    namuna_lugat = {belgi: tokenizer.stoi[belgi] for belgi in tokenizer.belgilar[:15]}
    print("Dastlabki belgilar -> indekslar:", namuna_lugat)

    # 4. Matnni indekslarga aylantirish va qayta tiklash sinovi
    namuna_matn = "Salom, sun'iy intellekt!"
    indekslar = tokenizer.encode(namuna_matn)
    print(f"\nMatn: {namuna_matn}")
    print(f"Indekslar: {indekslar}")
    print(f"Tiklangan: {tokenizer.decode(indekslar)}")

    # 5. O'quv (train) va tekshiruv (val) to'plamlarini tayyorlaymiz
    train_data, val_data = malumotni_tayyorlash(matn, tokenizer)
    print(f"\nO'quv ma'lumoti: {len(train_data)} token | Tekshiruv: {len(val_data)} token")


if __name__ == "__main__":
    main()
