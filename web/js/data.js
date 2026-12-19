/* Дані інтерфейсу ПЛЕЙНБУД — ЗГЕНЕРОВАНО tools/data_build.py, руками не правити. Джерела: config/business.json (реквізити), data/catalog.json (парк і матеріали, без цін), content/site.json (решта); факти каталогу від 03.10.2026 успадковано без нового затвердження; походження медіа — docs/PROVENANCE.md. */
window.PBT = {
 "business": {
  "brand": {
   "name": "ПЛЕЙНБУД",
   "nameUk": "ПЛЕЙНБУД",
   "alternateName": "PLAINBUD"
  },
  "legalName": "ТОВ «ПЛЕЙНБУД»",
  "edrpou": "45318076",
  "city": "Полтава",
  "region": "Полтавська область",
  "address": "36022, м. Полтава, вул. Небесної сотні, буд. 69 Б",
  "url": "https://plainbud.com.ua",
  "logo": "/media/logo/plainbud-logo.png",
  "contacts": {
   "phone": "+380675550317",
   "phone2": null,
   "email": "plainbud@gmail.com",
   "telegram": null,
   "viber": null,
   "whatsapp": null,
   "instagram": "https://www.instagram.com/plainbud.ua/",
   "tiktok": null,
   "facebook": null,
   "youtube": null
  },
  "responsiblePerson": "Любашевський Дмитро Васильович",
  "hours": {
   "mo-fr": null,
   "sa": null,
   "su": null,
   "dispatch": null
  },
  "regions": [
   "Полтавська",
   "Черкаська",
   "Дніпропетровська",
   "Харківська",
   "Київська",
   "Кіровоградська"
  ],
  "director": "Любашевський Дмитро Васильович",
  "bank": {
   "name": "АТ «А-БАНК»",
   "iban": "UA393077700000026008411259048"
  }
 },
 "cats": [
  {
   "id": "exc",
   "name": "Екскаватори",
   "lead": "Гусеничні екскаватори 22–44 т: котловани, траншеї, розробка ґрунту."
  },
  {
   "id": "amph",
   "name": "Амфібії й довгі стріли",
   "lead": "Амфібії та довгорукі екскаватори: водойми, мул, очерет, днопоглиблення."
  },
  {
   "id": "bull",
   "name": "Бульдозери",
   "lead": "Планування майданчиків, корчування, переміщення ґрунту."
  },
  {
   "id": "crane",
   "name": "Автокрани",
   "lead": "25–120 т, стріла до 70 м: монтаж, демонтаж, розбирання завалів."
  },
  {
   "id": "load",
   "name": "Навантажувачі",
   "lead": "Фронтальні, телескопічні, екскаватори-навантажувачі."
  },
  {
   "id": "road",
   "name": "Дорожня техніка",
   "lead": "Грейдер, котки, асфальтоукладач, мінітехніка."
  },
  {
   "id": "crush",
   "name": "Дробарки / Мульчери",
   "lead": "Дроблення бетону й каменю, мульчування порослі."
  },
  {
   "id": "trans",
   "name": "Трали / Самоскиди",
   "lead": "Перевезення негабариту до 60 т, самоскиди 30 т."
  }
 ],
 "fleet": [
  {
   "id": "e-1",
   "cat": "exc",
   "name": "Гусеничний екскаватор JCB JS220LC",
   "img": "media/park/e-1.webp",
   "specs": [
    {
     "k": "Маса",
     "v": "22 т"
    },
    {
     "k": "Витрата палива",
     "v": "11 л/год"
    }
   ],
   "unit": "год"
  },
  {
   "id": "e-2",
   "cat": "exc",
   "name": "Гусеничний екскаватор Volvo EC240",
   "img": "media/park/e-2.webp",
   "specs": [
    {
     "k": "Маса",
     "v": "23,5 т"
    },
    {
     "k": "Витрата палива",
     "v": "11 л/год"
    }
   ],
   "unit": "год"
  },
  {
   "id": "e-3",
   "cat": "exc",
   "name": "Гусеничний екскаватор Doosan DX300",
   "img": "media/park/e-3.webp",
   "specs": [
    {
     "k": "Маса",
     "v": "31 т"
    },
    {
     "k": "Витрата палива",
     "v": "19 л/год"
    }
   ],
   "unit": "год"
  },
  {
   "id": "e-4",
   "cat": "exc",
   "name": "Гусеничний екскаватор Volvo EC480",
   "img": "media/park/e-4.webp",
   "specs": [
    {
     "k": "Маса",
     "v": "47,3 т"
    },
    {
     "k": "Витрата палива",
     "v": "23 л/год"
    }
   ],
   "unit": "год"
  },
  {
   "id": "b-1",
   "cat": "bull",
   "name": "Бульдозер CAT D6R/T",
   "img": "media/park/b-1.webp",
   "specs": [
    {
     "k": "Маса",
     "v": "22 т"
    },
    {
     "k": "Витрата палива",
     "v": "20 л/год"
    }
   ],
   "unit": "год"
  },
  {
   "id": "b-2",
   "cat": "bull",
   "name": "Бульдозер SEM 816D",
   "img": "media/park/b-2.webp",
   "specs": [
    {
     "k": "Маса",
     "v": "19,8 т"
    },
    {
     "k": "Витрата палива",
     "v": "18 л/год"
    }
   ],
   "unit": "год"
  },
  {
   "id": "b-3",
   "cat": "bull",
   "name": "Бульдозер Komatsu D85EX",
   "img": "media/park/b-3.webp",
   "specs": [
    {
     "k": "Маса",
     "v": "30 т"
    },
    {
     "k": "Витрата палива",
     "v": "35 л/год"
    }
   ],
   "unit": "год"
  },
  {
   "id": "b-4",
   "cat": "bull",
   "name": "Бульдозер-викорчовувач Komatsu D61",
   "img": "media/park/b-4.webp",
   "specs": [
    {
     "k": "Маса",
     "v": "16,5 т"
    },
    {
     "k": "Витрата палива",
     "v": "15 л/год"
    }
   ],
   "unit": "год"
  },
  {
   "id": "ak-1",
   "cat": "crane",
   "name": "Автокран 25 т КрАЗ / МАЗ / КамАЗ",
   "img": "media/park/ak-1.webp",
   "specs": [
    {
     "k": "Вантажопідйомність",
     "v": "25 т"
    },
    {
     "k": "Довжина стріли",
     "v": "22 м"
    }
   ],
   "unit": "год"
  },
  {
   "id": "ak-2",
   "cat": "crane",
   "name": "Автокран 55 т Chang Jiang LT1055/1",
   "img": "media/park/ak-2.webp",
   "specs": [
    {
     "k": "Вантажопідйомність",
     "v": "55 т"
    },
    {
     "k": "Довжина стріли",
     "v": "41 м"
    }
   ],
   "unit": "год"
  },
  {
   "id": "ak-3",
   "cat": "crane",
   "name": "Автокран 70 т XCMG QY70KS",
   "img": "media/park/ak-3.webp",
   "specs": [
    {
     "k": "Вантажопідйомність",
     "v": "70 т"
    },
    {
     "k": "Довжина стріли",
     "v": "44,5 м"
    }
   ],
   "unit": "год"
  },
  {
   "id": "ak-4",
   "cat": "crane",
   "name": "Автокран 120 т Liebherr LTM 1120",
   "img": "media/park/ak-4.webp",
   "specs": [
    {
     "k": "Вантажопідйомність",
     "v": "120 т"
    },
    {
     "k": "Довжина стріли",
     "v": "66 м"
    }
   ],
   "unit": "год"
  },
  {
   "id": "pe-1",
   "cat": "amph",
   "name": "Плавучий екскаватор-амфібія Volvo EC210BLR",
   "img": "media/park/pe-1.webp",
   "specs": [
    {
     "k": "Виліт стріли",
     "v": "16,5 м"
    },
    {
     "k": "Витрата палива",
     "v": "20 л/год"
    }
   ],
   "unit": "год"
  },
  {
   "id": "pe-2",
   "cat": "amph",
   "name": "Плавучий екскаватор-амфібія Hyundai 140-7A Big Float",
   "img": "media/park/pe-2.webp",
   "specs": [
    {
     "k": "Виліт стріли",
     "v": "14 м"
    },
    {
     "k": "Витрата палива",
     "v": "18 л/год"
    }
   ],
   "unit": "год"
  },
  {
   "id": "pe-3",
   "cat": "amph",
   "name": "Екскаватор із довгою стрілою Volvo EC210",
   "img": "media/park/pe-3.webp",
   "specs": [
    {
     "k": "Виліт стріли",
     "v": "17 м"
    },
    {
     "k": "Витрата палива",
     "v": "17 л/год"
    }
   ],
   "unit": "год"
  },
  {
   "id": "pe-4",
   "cat": "amph",
   "name": "Екскаватор із довгою стрілою Hitachi ZX210LC",
   "img": "media/park/pe-4.webp",
   "specs": [
    {
     "k": "Виліт стріли",
     "v": "16,5 м"
    },
    {
     "k": "Витрата палива",
     "v": "18 л/год"
    }
   ],
   "unit": "год"
  },
  {
   "id": "tr-1",
   "cat": "trans",
   "name": "Трал 40 т",
   "img": "media/park/tr-1.webp",
   "specs": [
    {
     "k": "Вантажопідйомність",
     "v": "40 т"
    },
    {
     "k": "Довжина",
     "v": "12 м"
    }
   ],
   "unit": "км"
  },
  {
   "id": "tr-2",
   "cat": "trans",
   "name": "Трал 60 т",
   "img": "media/park/tr-2.webp",
   "specs": [
    {
     "k": "Вантажопідйомність",
     "v": "60 т"
    },
    {
     "k": "Довжина",
     "v": "22 м"
    }
   ],
   "unit": "км"
  },
  {
   "id": "tr-3",
   "cat": "trans",
   "name": "Напівпричепи",
   "img": "media/park/tr-3.webp",
   "specs": [
    {
     "k": "Вантажопідйомність",
     "v": "40 т"
    }
   ],
   "unit": "км"
  },
  {
   "id": "tr-4",
   "cat": "trans",
   "name": "Самоскиди",
   "img": "media/park/tr-4.webp",
   "specs": [
    {
     "k": "Вантажопідйомність",
     "v": "30 т"
    }
   ],
   "unit": "км"
  },
  {
   "id": "nav-1",
   "cat": "load",
   "name": "Фронтальний навантажувач Caterpillar 972K",
   "img": "media/park/nav-1.webp",
   "specs": [
    {
     "k": "Маса",
     "v": "26,2 т"
    },
    {
     "k": "Місткість ковша",
     "v": "4,8 м³"
    }
   ],
   "unit": "год"
  },
  {
   "id": "nav-2",
   "cat": "load",
   "name": "Фронтальний навантажувач Doosan DL400",
   "img": "media/park/nav-2.webp",
   "specs": [
    {
     "k": "Маса",
     "v": "23 т"
    }
   ],
   "unit": "год"
  },
  {
   "id": "nav-3",
   "cat": "load",
   "name": "Екскаватор-навантажувач JCB 3CX",
   "img": "media/park/nav-3.webp",
   "specs": [
    {
     "k": "Маса",
     "v": "7,4 т"
    },
    {
     "k": "Глибина копання",
     "v": "4,75 м"
    }
   ],
   "unit": "год"
  },
  {
   "id": "nav-4",
   "cat": "load",
   "name": "Телескопічний навантажувач JCB 540-140",
   "img": "media/park/nav-4.webp",
   "specs": [
    {
     "k": "Вантажопідйомність",
     "v": "4 т"
    },
    {
     "k": "Висота підйому",
     "v": "13,8 м"
    }
   ],
   "unit": "год"
  },
  {
   "id": "dor-1",
   "cat": "road",
   "name": "Автогрейдер SEM 919",
   "img": "media/park/dor-1.webp",
   "specs": [
    {
     "k": "Маса",
     "v": "15,4 т"
    },
    {
     "k": "Відвал",
     "v": "4 м"
    }
   ],
   "unit": "год"
  },
  {
   "id": "dor-2",
   "cat": "road",
   "name": "Котки дорожні та ґрунтові",
   "img": "media/park/dor-2.webp",
   "specs": [
    {
     "k": "Маса",
     "v": "4, 6, 12, 18 т"
    }
   ],
   "unit": "год"
  },
  {
   "id": "dor-3",
   "cat": "road",
   "name": "Асфальтоукладач гусеничний Vögele",
   "img": "media/park/dor-3.webp",
   "specs": [
    {
     "k": "Маса",
     "v": "21 т"
    }
   ],
   "unit": "год"
  },
  {
   "id": "dor-4",
   "cat": "road",
   "name": "Мініекскаватор-навантажувач",
   "img": "media/park/dor-4.webp",
   "specs": [
    {
     "k": "Маса",
     "v": "4 т"
    }
   ],
   "unit": "год"
  },
  {
   "id": "dm-1",
   "cat": "crush",
   "name": "Мобільна дробарка Gasparin Impianti",
   "img": "media/park/dm-1.webp",
   "specs": [
    {
     "k": "Тип",
     "v": "щокова"
    },
    {
     "k": "Хід",
     "v": "гусеничний"
    }
   ],
   "unit": "год"
  },
  {
   "id": "dm-2",
   "cat": "crush",
   "name": "Мобільна щокова дробарка Extec C12+",
   "img": "media/park/dm-2.webp",
   "specs": [
    {
     "k": "Продуктивність",
     "v": "до 400 т/год"
    },
    {
     "k": "Маса",
     "v": "46,4 т"
    }
   ],
   "unit": "год"
  },
  {
   "id": "dm-3",
   "cat": "crush",
   "name": "Мульчер на базі мінінавантажувача Gehl 7800",
   "img": "media/park/dm-3.webp",
   "specs": [
    {
     "k": "Вантажопідйомність",
     "v": "1,6 т"
    },
    {
     "k": "Хід",
     "v": "колісний"
    }
   ],
   "unit": "год"
  },
  {
   "id": "dm-4",
   "cat": "crush",
   "name": "Мульчер Raptor 300",
   "img": "media/park/dm-4.webp",
   "specs": [
    {
     "k": "Потужність",
     "v": "275 к.с."
    },
    {
     "k": "Хід",
     "v": "гусеничний"
    }
   ],
   "unit": "год"
  }
 ],
 "materials": [
  {
   "id": "sand-y",
   "group": "Пісок",
   "name": "Пісок кар’єрний жовтий",
   "unit": "м³",
   "img": "media/mat/mat-1.webp",
   "doc": "протокол випробувань, сертифікат"
  },
  {
   "id": "sand-w",
   "group": "Пісок",
   "name": "Пісок річковий митий білий",
   "unit": "м³",
   "img": "media/mat/mat-2.webp",
   "doc": "протокол випробувань, Кременчуцький річковий порт, 2024"
  },
  {
   "id": "gr-5-20",
   "group": "Щебінь гранітний",
   "name": "Фракція 5–20 мм",
   "unit": "т",
   "img": "media/mat/mat-3.webp",
   "doc": "паспорт якості, фракція 5–20"
  },
  {
   "id": "gr-20-40",
   "group": "Щебінь гранітний",
   "name": "Фракція 20–40 мм",
   "unit": "т",
   "img": "media/mat/mat-4.webp",
   "doc": "паспорт якості, фракція 20–40"
  },
  {
   "id": "gr-40-70",
   "group": "Щебінь гранітний",
   "name": "Фракція 40–70 мм",
   "unit": "т",
   "img": "media/mat/mat-5.webp",
   "doc": "паспорт якості, фракція 40–70"
  },
  {
   "id": "otsiv",
   "group": "Щебінь гранітний",
   "name": "Відсів гранітний",
   "unit": "т",
   "img": "media/mat/mat-6.webp",
   "doc": "паспорт якості, фракція 0–5"
  },
  {
   "id": "shps",
   "group": "Суміші",
   "name": "ЩПС 0–40, 0–70",
   "unit": "т",
   "img": "media/mat/mat-7.webp",
   "doc": "сертифікат відповідності С7/С5"
  },
  {
   "id": "but",
   "group": "Суміші",
   "name": "Бутовий камінь",
   "unit": "т",
   "img": "media/mat/mat-8.webp",
   "doc": "паспорт якості"
  }
 ],
 "jobs": [
  {
   "id": "voda",
   "t": "Очищення водойм",
   "v": "Амфібія заходить туди, куди берегова техніка не дійде.",
   "b": [
    "Днопоглиблення",
    "Мул, очерет, корчі",
    "Намив земснарядом"
   ],
   "img": "media/svc/u-4.webp",
   "req": "rent",
   "subject": "Екскаватор-амфібія",
   "video": "job-voda"
  },
  {
   "id": "zemlia",
   "t": "Земляні роботи",
   "v": "Котлован, траншея, планування — рахуємо за зміну, не за обіцянки.",
   "b": [
    "Риття котлованів",
    "Розробка ґрунту",
    "Планування бульдозером"
   ],
   "img": "media/svc/u-1.webp",
   "req": "rent",
   "subject": "Гусеничний екскаватор 22 т",
   "video": "job-zemlia"
  },
  {
   "id": "trans",
   "t": "Перевезення негабариту",
   "v": "Трал 40 або 60 т — техніка на об’єкті в домовлений день.",
   "b": [
    "Трал до 60 т",
    "Вивіз будівельного сміття",
    "Пісок і щебінь самоскидами"
   ],
   "img": "media/svc/u-2.webp",
   "req": "transport",
   "subject": "Перевезення техніки тралом",
   "video": "job-trans"
  },
  {
   "id": "lis",
   "t": "Розчищення ділянок, корчування",
   "v": "Мульчер і дробарка замість бригади з пилами.",
   "b": [
    "Рубка дерев",
    "Корчування пнів",
    "Мульчування порослі"
   ],
   "img": "media/svc/u-3.webp",
   "req": "rent",
   "subject": "Мульчер",
   "video": "job-lis"
  },
  {
   "id": "demont",
   "t": "Демонтаж",
   "v": "Гідромолот, гідроножиці, кран — від стіни до вивозу.",
   "b": [
    "Знесення будівель",
    "Гідромолот, гідроножиці",
    "Розбирання завалів автокраном"
   ],
   "img": "media/svc/u-5.webp",
   "req": "rent",
   "subject": "Демонтаж: екскаватор із гідромолотом",
   "video": "job-demont"
  }
 ],
 "proof": [
  {
   "video": "proof-amph",
   "poster": "media/video/proof-amph.webp",
   "t": "Екскаватор-амфібія",
   "s": "очищення заболоченої ділянки, Полтавщина",
   "url": "media/video/proof-amph.mp4"
  },
  {
   "video": "proof-long",
   "poster": "media/video/proof-long.webp",
   "t": "Довгорукий екскаватор",
   "s": "«тут вода знову стане прозорою»",
   "url": "media/video/proof-long.mp4"
  },
  {
   "video": "proof-sunset",
   "poster": "media/video/proof-sunset.webp",
   "t": "Hyundai на тралі",
   "s": "доставка амфібії на об’єкт",
   "url": "media/video/proof-sunset.mp4"
  },
  {
   "video": "proof-trailer",
   "poster": "media/video/proof-trailer.webp",
   "t": "MAN + трал 60 т",
   "s": "JCB JS260 їде на об’єкт",
   "url": "media/video/proof-trailer.mp4"
  },
  {
   "video": "proof-night",
   "poster": "media/video/proof-night.webp",
   "t": "Нічна зміна",
   "s": "робота техніки в темну пору доби",
   "url": "media/video/proof-night.mp4"
  },
  {
   "video": "proof-winter",
   "poster": "media/video/proof-winter.webp",
   "t": "Зима — не пауза",
   "s": "розчищення взимку",
   "url": "media/video/proof-winter.mp4"
  }
 ],
 "regions": [
  "Полтавська",
  "Черкаська",
  "Дніпропетровська",
  "Харківська",
  "Київська",
  "Кіровоградська"
 ],
 "video": "media/video/"
};
