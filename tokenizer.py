try:
    import torch
except ImportError:
    torch = None


def matn_yuklash(fayl_yoli: str = "data.txt") -> str:
    """Matn faylini UTF-8 kodlashida o'qib qaytaradi."""
    with open(fayl_yoli, "r", encoding="utf-8") as f:
        return f.read()


class CharTokenizer:
    """Matnni har bir belgi (harf, bo'shliq, tinish belgisi) bo'yicha raqamga aylantiruvchi tokenizer."""

    def __init__(self, matn: str = "", belgilar: list[str] | None = None) -> None:
        # Agar tayyor belgilar ro'yxati berilmasa, matndagi barcha noyob belgilarni yig'amiz
        if belgilar is None:
            if not matn:
                raise ValueError("Tokenizer yaratish uchun matn yoki belgilar ro'yxati kerak.")
            self.belgilar = sorted(list(set(matn)))
        else:
            self.belgilar = list(belgilar)

        # Lug'at hajmi — model biladigan jami belgilar soni
        self.vocab_size = len(self.belgilar)

        # stoi (string to integer): belgini raqamga aylantirish xaritasi
        self.stoi = {belgi: idx for idx, belgi in enumerate(self.belgilar)}
        # itos (integer to string): raqamni qayta belgiga aylantirish xaritasi
        self.itos = {idx: belgi for idx, belgi in enumerate(self.belgilar)}

    def encode(self, matn: str) -> list[int]:
        """Matnni token ID lar (butun sonlar) ro'yxatiga o'giradi."""
        tokenlar = []
        for belgi in matn:
            if belgi not in self.stoi:
                raise ValueError(f"Noma'lum belgi topildi: {belgi!r}")
            tokenlar.append(self.stoi[belgi])
        return tokenlar

    def decode(self, tokenlar: list[int]) -> str:
        """Token ID lar ro'yxatini qayta o'qiladigan matnga birlashtiradi."""
        return "".join(self.itos[idx] for idx in tokenlar)


def malumotni_tayyorlash(
    matn: str, tokenizer: CharTokenizer, train_ulushi: float = 0.9
):
    """Matnni PyTorch tenzoriga o'girib, o'quv (train) va tekshiruv (val) qismlariga ajratadi."""
    if torch is None:
        raise RuntimeError("malumotni_tayyorlash uchun PyTorch (torch) o'rnatilgan bo'lishi kerak.")
    # Token ID larni 1 o'lchamli butun sonli tenzorga aylantiramiz
    data = torch.tensor(tokenizer.encode(matn), dtype=torch.long)

    # Ma'lumotning 90% qismini o'rgatishga, 10% qismini tekshirishga ajratamiz
    ajratish_nuqtasi = int(train_ulushi * len(data))
    train_data = data[:ajratish_nuqtasi]
    val_data = data[ajratish_nuqtasi:]
    return train_data, val_data


if __name__ == "__main__":
    # 1. Ma'lumotni yuklash
    matn = matn_yuklash("data.txt")
    print(f"Jami belgilar soni: {len(matn)}")

    # 2. Tokenizerni yaratish
    tokenizer = CharTokenizer(matn)
    print(f"Lug'at hajmi (vocab_size): {tokenizer.vocab_size}")
    print("Lug'atdagi belgilar:", "".join(tokenizer.belgilar).replace("\n", "\\n"))

    # 3. Kodlash (encode) va qayta tiklash (decode) ni sinab ko'rish
    namuna = "Salom, sun'iy intellekt!"
    kodlangan = tokenizer.encode(namuna)
    tiklangan = tokenizer.decode(kodlangan)
    print(f"\nNamuna matn: {namuna}")
    print(f"Token ID lar: {kodlangan}")
    print(f"Qayta tiklangan: {tiklangan}")

    # 4. O'quv va tekshiruv tenzorlarini yaratish
    train_data, val_data = malumotni_tayyorlash(matn, tokenizer)
    print(f"\ntrain_data shakli: {train_data.shape}, turi: {train_data.dtype}")
    print(f"val_data shakli: {val_data.shape}, turi: {val_data.dtype}")
