# SPDX-FileCopyrightText: 2026 Brad Barnett
#
# SPDX-License-Identifier: MIT

"""qrio's contract. Runs on MicroPython (unix and boards) and on CPython.

    micropython test_qrio.py
    python3 test_qrio.py

The QR codes are stored as modules (see make_fixtures.py) and drawn here, so
the test needs no files and no camera. Bars fixed before the first run:

- every code decodes to its payload in every pixel format, drawn turned
  four ways and with noise on top, and `find()` puts its corners
  where the drawing put them;
- ODD_BYTES reads the odd bytes and EVEN_BYTES the even ones (CircuitPython
  reads the even ones for both), and each finds nothing in the other's
  layout;
- `data_type` names the encoding the code declares, and is None when it
  declares none (CircuitPython names quirc's mode by mistake);
- the buffer is never written, a longer one is fine, a shorter one raises
  IndexError for every format, and the payload is a copy: overwriting the
  frame after the call changes nothing already returned;
- a buffer at an odd address decodes, in the 16-bit formats too;
- sizes: 1 to 16383 a side and 67,108,864 pixels in all, checked before any
  memory is taken; changing width or height keeps the decoder working;
- bad arguments raise, and a deinited decoder raises ValueError;
- repeated decoding doesn't grow the heap, and deinit() gives it back
  (MicroPython);
- random pictures and a code with bytes flipped never crash it.
"""

import sys
import time

import qrio

# --- fixtures begin (make_fixtures.py writes this) ---
FIXTURES = [
    ('numeric', b'0123456789012345', None, 21, [
        '1fd17f',
        '105a41',
        '175f5d',
        '17555d',
        '174f5d',
        '105541',
        '1fd57f',
        '000000',
        '19c12f',
        '1b11cf',
        '135133',
        '03bf10',
        '1b66e3',
        '00131f',
        '1fca6c',
        '1054ec',
        '1755f1',
        '1749cf',
        '17459c',
        '105f16',
        '1fde43',
    ]),
    ('alphanumeric', b'HELLO WORLD 123 $%*+-./:', None, 21, [
        '1fd67f',
        '104941',
        '175b5d',
        '17535d',
        '17545d',
        '104741',
        '1fd57f',
        '000100',
        '1e569d',
        '0721ef',
        '0052e4',
        '11bdd6',
        '117244',
        '001166',
        '1fcaaa',
        '104464',
        '174fa2',
        '17515a',
        '175a18',
        '105ce8',
        '1fda26',
    ]),
    ('url', b'https://example.com/a?b=c&d=e', None, 25, [
        '1fdf47f',
        '1051d41',
        '174e95d',
        '1740c5d',
        '175445d',
        '105d441',
        '1fd557f',
        '0019700',
        '1cd85f3',
        '1a92aeb',
        '145f29d',
        '1eb5528',
        '13cf361',
        '08af363',
        '1bd7fcd',
        '06975b8',
        '1e7f5f2',
        '001ed11',
        '1fc6151',
        '105a712',
        '17433f0',
        '174b096',
        '17527bb',
        '10513f0',
        '1fdc549',
    ]),
    ('wifi', b'WIFI:T:WPA;S:Bench Net;P:pa55w0rd!;;', None, 29, [
        '1fd82a7f',
        '10405141',
        '1753b75d',
        '175a115d',
        '175eee5d',
        '10494341',
        '1fd5557f',
        '000ae800',
        '1e50ea9d',
        '0a080b56',
        '06d0515e',
        '17b3d108',
        '174a2a3c',
        '1206ac00',
        '08cd527f',
        '1125b4c8',
        '1cea059d',
        '0635a001',
        '10ef2430',
        '06252da7',
        '095389f7',
        '001dd114',
        '1fc78f52',
        '10481511',
        '17497df8',
        '175f6ead',
        '175e8625',
        '105a515a',
        '1fd5576e',
    ]),
    ('utf8', b'h\xc3\xa9llo \xe2\x9c\x93 \xe6\x97\xa5\xe6\x9c\xac', 'utf-8', 25, [
        '1fc5b7f',
        '1054941',
        '1741a5d',
        '175d45d',
        '174815d',
        '105b241',
        '1fd557f',
        '000e100',
        '1f7a1aa',
        '1c15b05',
        '0874e18',
        '1e118f8',
        '0ccd587',
        '15b014f',
        '12e731d',
        '15126cf',
        '11c21f1',
        '0019f11',
        '1fd4d5f',
        '1045914',
        '175d7f8',
        '1758373',
        '175f1bd',
        '105a656',
        '1fd222b',
    ]),
    ('iso8859_2', b'Za\xbf\xf3\xb3\xe6 g\xea\xb6l\xb1 ja\xbc\xf1', 'iso_8859-2', 25, [
        '1fc9c7f',
        '1053c41',
        '175f75d',
        '174e95d',
        '175085d',
        '105ae41',
        '1fd557f',
        '0019000',
        '1a64176',
        '1486043',
        '13ec2a4',
        '021055a',
        '196111f',
        '09873c8',
        '16e919b',
        '0835c64',
        '1b5edfd',
        '0018114',
        '1fdc95b',
        '1042b1e',
        '17435f9',
        '175f93e',
        '1743d1d',
        '105faab',
        '1fda62b',
    ]),
    ('binary', b'\x00\x01\x02\x03\x04\x05\x06\x07\x08\t\n\x0b\x0c\r\x0e\x0f\x10\x11\x12\x13\x14\x15\x16\x17\x18\x19\x1a\x1b\x1c\x1d\x1e\x1f !"#$%&\'()*+,-./\xc8\xc9\xca\xcb\xcc\xcd\xce\xcf\xd0\xd1\xd2\xd3\xd4\xd5\xd6\xd7\xd8\xd9\xda\xdb\xdc\xdd\xde\xdf\xe0\xe1\xe2\xe3\xe4\xe5\xe6\xe7\xe8\xe9\xea\xeb\xec\xed\xee\xef\xf0\xf1\xf2\xf3\xf4\xf5\xf6\xf7\xf8\xf9\xfa\xfb\xfc\xfd\xfe\xff', None, 37, [
        '1fc5e8c77f',
        '105fcf5241',
        '175486f25d',
        '17494dc15d',
        '175a7a8c5d',
        '1056052e41',
        '1fd555557f',
        '0015e62400',
        '1a60fb1a76',
        '0f01d73a22',
        '0d7ef86559',
        '07a94b3f78',
        '1aceb23e77',
        '02a5454306',
        '12413239c3',
        '08b7465f69',
        '035e287751',
        '0ca3922eb0',
        '184ee680e9',
        '1388b371bf',
        '12f8f11ac7',
        '18a1db0a2e',
        '184365d8e1',
        '06062c588a',
        '1dfab83e55',
        '0f9949830a',
        '16d8676c6f',
        '0d2e130ada',
        '1ff20a77f1',
        '001792ed1c',
        '1fdf3f5951',
        '104ac5071e',
        '1748d119f6',
        '1755dbc2af',
        '1742308dff',
        '105b790cb8',
        '1fdc983da7',
    ]),
    ('limit_v24', b'FQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRC', None, 113, [
        '1fdf962409406b09b074f94f6b17f',
        '105ded6e93cbd2b3299c53e7d2041',
        '175b0f3b868bc3b638582693d3e5d',
        '1757832da0e5e15c163e7cd5f175d',
        '174e6927f5b0b5f9436bfd906405d',
        '105d2a6c7f291d13cbd245299c641',
        '1fd5555555555555555555555557f',
        '0008823c7e385b169bd34538d8200',
        '19cb3757e3e9cdf73a0efce9c172f',
        '172ceeecc943670da0a44a436bdf2',
        '12c25271ac142246d6e3ac142f8a7',
        '063bcf9b069bd8b5385806bbd120d',
        '17e8749e5f320ea0e9cd532a0c71c',
        '168e6d84f594a40a4367f980a6d10',
        '1472d20d82d2e12c14236ed6c3054',
        '00a88f273d305b06bbd9c538688fe',
        '135f34d26029cc9f2e0d98e9fd4af',
        '1620ec2cca83673584a47e4357ed2',
        '134a7273acd42242d2c3a41423b87',
        '02bbcc18063bd8bd38680ebad822d',
        '1f60569d5f260e6029fd532d0db0c',
        '10067e87f58ca6ca8357f981a7110',
        '0d7fd20d82dacaacd6236ef2c3454',
        '18ac8c273d3061063ad8c500688fe',
        '1356aed2a0293c9f250d9c19fd4af',
        '06011a2c0a8397358ea376b357e16',
        '03fe7677ccd4e3f2facb7cd623bf7',
        '0b13c814763a591d00604438d8319',
        '1f53929d6f640350193dd52501954',
        '19143e84458dab1ab397468fa3310',
        '05fe5a17c2bacffed6e37efac95f5',
        '012fc4137d0062443858c1006b95f',
        '1357a6b36c193e4ca501c0193e70e',
        '07301a9146b39764cfaba2b394fae',
        '07ee7a2802d6e132bacd36d6c39eb',
        '0f23c485be385aad8063ed3848251',
        '195392b4ede582fc193ef86521804',
        '1eb43f82854fab96b3949ecfbb1a2',
        '056e692be23a4dc2d6e30ab8cd5e7',
        '002fd4874d80624d3848c1036385d',
        '12dff6b75c153e5ce531c01a3eb0c',
        '053cea8176bf97464fbbe2b0943ae',
        '05649a2802dac002384db6f6c358b',
        '08ab6485bd304bad83e3ed1868a61',
        '13ddb2b4e0e5f1fc163ef8c5318b4',
        '143d3f828a4f4856bc949e5fdb192',
        '1566d92bee380f02dac308384d5e7',
        '09a9e4874583e2ad1068c283e3a5d',
        '12ecf67f5c1632f8c5f143163e80c',
        '152d720d76bc9b567f5b6dbc941ac',
        '1554da6402facc04380dfafac3508',
        '08ab2053bd1063ae83e3810069aa2',
        '13fdb627e0d5f1ff1632fcd5f39f7',
        '151d33c44a5b5b15bc98c67f5851e',
        '1556d9ad6c300f52facd54382d35b',
        '0b19e19c468be31d00614683d3111',
        '13f0f4cfdfd631f0ddf37f1602bf4',
        '17957083f57c98fa7f5a91bca80fc',
        '11cce9e2423accac302d82facd5e8',
        '0f1b22d0fd80620683d3a90263be2',
        '10458624a0d9ff5fd602fcd6f25a7',
        '14a533cf4a735af57ca8427e58f0e',
        '1cdcf9aa6c342be238cd10102da5b',
        '1315f29cc68bd10d82637abbd3001',
        '135cd2c89fd6c0f0dbf23fe602b54',
        '169b7383757c684a7258814ca80fc',
        '1947e5e2623a0d9c14299a38cd5e8',
        '1e142ad0cd82e136bbdbbc8363bca',
        '18c5ce26905bfe5fe6c2fbdafa5bf',
        '04a473cc7a3056f54c68497058f3d',
        '0d5ffd996c942360380d10142ba59',
        '121432afc6bbd9cc83e3babbd0003',
        '12ddde1893e6c0b2dafeffe6c1b54',
        '16a87f73794c6a4a3054414c6b0f0',
        '1d47e8c2ae380f9c94231c382d5e4',
        '1e242de00683e1363bd8b683c3b0e',
        '1ed5cf36521a3c53e6c1d35ace55f',
        '0684725cf9b016f94c6b797074ffc',
        '0bffcfc7ccd463fc380dfc9623bf8',
        '111421ec763bdb1683c346b8d8112',
        '15557f3d63eac3531a0e57e5c1757',
        '1118df5c49406919b044454f6bf10',
        '1bfc68c7ec342ffcd663fc182dbf4',
        '19299de5468bc26638d8e293d31ee',
        '0dc47f3c1f1a1c33e9c1772ace6ff',
        '188ad258b5b085b9436bbdb064e5c',
        '1a7fafc080d6e3bc342d3ed663908',
        '082951e6be385b969bd3dd38580e2',
        '0d45f7bfe3e9cdcb2a0e08e9c16f7',
        '1889db9a4943667d80a412436bf52',
        '1b7c2c232c142026d6e384142d907',
        '09295915469bd8553858e2bbd10ed',
        '0dc4770c1f3e0c30e9cd772a0ce9c',
        '188adae0b5b4a5ba4367bd80a5b20',
        '197fadac82d2e3bc14237ed6c3174',
        '0c295bdabd385b56bbd91d38688de',
        '0f4df58be029cd0f260d08e9fd6ff',
        '1e0dda6e4a8366b584a6524357f52',
        '1b4c3ee32cd420b2d2c3841423907',
        '0f216ad5463bd85d3868eebad80ed',
        '1bd4750c1f26000029fd7b250da1c',
        '1eaae9e2b58ca5ba8357b182a73a0',
        '06d49eaf82dacbbcd62366f2c34f4',
        '069d4ad9bd306b563ad83d086895e',
        '126e1587e0293dff2509fc19fd5ff',
        '0017356c4a8397158ca746b357f1e',
        '1fc8bac54cd4e152facbd6d623b57',
        '1058aee4763a5b1d0060c438d8319',
        '17563d3fefe503f0193d7d25099fc',
        '174a29d4c58fab0ab397f98fa31f0',
        '17449ea182bacd4ed6e3aefac94a7',
        '105c8adb3d0061b4385805006ba0f',
        '1fde19826c193d2d650190193e71e',
    ]),
    ('limit_v17', b'FQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQBMXITEPALWHSDOZKVGRCNYJUFQ', None, 85, [
        '1fd2d9abd75656bdbd957f',
        '105fdd02811100f6444e41',
        '174e66d59ffff7eeeeec5d',
        '174f2251a2a6e21985425d',
        '175461bbf56475fdae845d',
        '105ee9ab10002115555241',
        '1fd555555555555555557f',
        '0014401b14646f19999800',
        '1cd1efbffc781ff67ab2f3',
        '18ae5e5429a99a4062505e',
        '1ad6e2ba347465c9999a75',
        '15abfa0a76000b355554a9',
        '0443beac59591ee67ab265',
        '1429da46ab8a9850625108',
        '1f76bc7edcfffd4bbbb875',
        '05054fc1a0c08b01115d29',
        '14d19e6bf5955beab23ee5',
        '1824f540b3c29850606198',
        '00e710fae5e6ed888aaa51',
        '0f1456b5322aaa91111a28',
        '07713aaf791d5beab23efd',
        '1a1e7d472a9b8a534061de',
        '0ddb08464ddd656a999a71',
        '1836d599c666ce19dddc28',
        '047782e85591d6a6ba32b4',
        '122595452a9b88570425c8',
        '04f6de8a044475e8aaa951',
        '0e2b25b9d222aa255555a8',
        '19f922e9f591d7f7ab23f5',
        '1d1c515719b8a914062710',
        '055e9acd5ddee559999b55',
        '171cff47128a891115df19',
        '0bfa67ebf3c791fb23edff',
        '00905d668a9aa854060524',
        '0cd2bb475fcfeda888ab2d',
        '0dbb6075b4eeee99991288',
        '01558ae931d592fb23ecde',
        '0c36bc5488a9b8573404a2',
        '06d6fea1555555aaa9996d',
        '07209d1c6e2eab65559aab',
        '0a6906a5795992fb23efde',
        '061870168c2db8573407b4',
        '0cf21e26dc4c47b99bbb5d',
        '139e06eecccc023d5556ab',
        '0a41aee99591d663ef6657',
        '1dafa856e8a9b8573404f4',
        '01e28aaaf555dfbba889c9',
        '010cdc4f2888a415199a8a',
        '1b4002af7d591e532fe65f',
        '1aa4705689b8a8515371b2',
        '0943d956dffddfbbbbbbd9',
        '1815284e5cccc3999112aa',
        '07f046affd591ff23ef7fe',
        '1b1e61451a9b8b13406310',
        '055bd68955556f5a889b59',
        '05148c5d18a8a51559991a',
        '0ffb9ebffc781df23ef7ff',
        '1638125509a99a81734126',
        '096a70b37c7447e999bb55',
        '1f86fec1a884464ddd5669',
        '03dac2aea91d599ef6f477',
        '1031a9475b8a9991734120',
        '1c41c56f5fddddebba8b35',
        '0424b8c120c00241111059',
        '1bc77e69f59558def6795e',
        '1da3a54352d30b625171a2',
        '0d4cc35177f7dfeaaaaa61',
        '14a8dd1926662249111078',
        '1e6a76aebd595856f67b7e',
        '19183d454a9b8a525171a4',
        '164a13df5eeecde9999ae1',
        '0da54eeda8884651999828',
        '1b5dbaead591d592fe7777',
        '05aa15469a9b8a66153520',
        '1d77bb12f77755eaaaaa71',
        '0a979911ba66625dd554e8',
        '104396ebf1d595ff6f65fe',
        '0015005719b8a91517371e',
        '1fcac9dd5eeccd59998b55',
        '10537f211e000311111319',
        '174173e9f3c793ff67abf5',
        '17413d64da98b9862517a8',
        '175e0f45c7cffe2aaaa9df',
        '105a0d33aa666519999ac8',
        '1fd0eeeb51d592af67a90d',
    ]),
    ('long', b'DKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRYFMTAHOVCJQXELSZGNUBIPWDKRY', None, 69, [
        '1fd7655dd56645677f',
        '10558be19a202b8841',
        '1748a2f936f7d93c5d',
        '174b5a8881ae62a95d',
        '1755ed55df56754d5d',
        '105f209e118230ac41',
        '1fd55555555555557f',
        '001914e871c2604c00',
        '1cd907775f59d15bf3',
        '1f92022aa69ba99aac',
        '07c875ea1956fd7771',
        '1026ced2696e0485c8',
        '0df7a7754cd51dd7d5',
        '098382229a98aa9a94',
        '18f97e9c95e75fd651',
        '0ea1c52dab24c8684a',
        '18ef67557f159d57d6',
        '1ab70a2280ba99baa8',
        '016f53e875c56decf9',
        '0728f6db28484ea608',
        '054b755756dd51d91d',
        '17bceaa22c8aa98aa0',
        '045dc907bdde56ffd5',
        '11213972ab84a60b68',
        '0ec2d55767d559d5de',
        '09138aa218a89baa9a',
        '1d6d968171ede45de9',
        '0589c34dabca68402a',
        '05ff15777d1d951f1c',
        '0195e2aa22ba98aab2',
        '087b187bd97ecd6549',
        '16b778962842a08ec9',
        '1df75f775f9d559ff7',
        '111da22a9189ba891c',
        '13582487b564fed555',
        '0b1f8a45f1a6082918',
        '0dfd37755f51d953f5',
        '1017a22293a98baae4',
        '0a5b8e7d79c76fed7d',
        '06b0e09b7228c0a1aa',
        '1d44f7554559d51abf',
        '09a57a22109bb89960',
        '11eea8f6effd76ce71',
        '0f3f3eb46e808e2999',
        '117cb55776951d937d',
        '08066aa21a99ba9aa6',
        '19522f1c63dfd47c45',
        '1bbd230af60826c10b',
        '1043dd7776519d53be',
        '192a62aa19ab89bb69',
        '00d4cf61fb7dcf547e',
        '15a9d4e86ac2a04d1a',
        '0dd8577775d911da5f',
        '0a91e22a9a9ba99a6c',
        '084635da2556fdf751',
        '04268e42ba6e048538',
        '034b977566d51dd7d5',
        '0b9dc22291b89ab8a4',
        '15f01e9cb9e75fd559',
        '1015852d9624c0698a',
        '137af7555f1d915ff6',
        '001aea22b1ba99bb18',
        '1fcbd1eb75cd65ed59',
        '105916d031484ea518',
        '174bb1577fdd51dbfd',
        '174a62a20b89ab88c0',
        '17563907bcde56fdd7',
        '105ea9728a04a6cb98',
        '1fd7d5775515d9155d',
    ]),
]
# --- fixtures end ---

# The "limit_" codes are the largest the tests prove, and are drawn once each, in
# t_limit(): the other tests turn, damage and repack each code in every format.
COMMON = [case for case in FIXTURES if not case[0].startswith("limit_")]

LITTLE = sys.byteorder == "little"
P = qrio.PixelPolicy
POLICIES = [("EVERY_BYTE", P.EVERY_BYTE, 1), ("RGB565", P.RGB565, 2), ("RGB565_SWAPPED", P.RGB565_SWAPPED, 2),
            ("EVEN_BYTES", P.EVEN_BYTES, 2), ("ODD_BYTES", P.ODD_BYTES, 2)]
QUIET = 4
DARK, LIGHT = 25, 230


def expect_raises(kind, call, text=""):
    try:
        call()
    except kind as e:
        assert text in str(e), "%r lacks %r" % (str(e), text)
        return
    raise AssertionError("no %s" % kind.__name__)


class Noise:
    """xorshift32: the same bytes on every interpreter."""

    def __init__(self, seed):
        self.s = seed & 0xFFFFFFFF or 1

    def next(self):
        s = self.s
        s ^= (s << 13) & 0xFFFFFFFF
        s ^= s >> 17
        s ^= (s << 5) & 0xFFFFFFFF
        self.s = s
        return s


def modules_of(rows, size):
    """The code's rows of hex as a list of lists of 0 and 1."""
    out = []
    for row in rows:
        bits = []
        for ch in row:
            n = int(ch, 16)
            bits += [(n >> 3) & 1, (n >> 2) & 1, (n >> 1) & 1, n & 1]
        # The row was written left-padded in whole nibbles.
        out.append(bits[len(bits) - size:])
    return out


def transform(mods, turns, mirror):
    """The module grid turned by `turns` quarter turns, after a mirror."""
    if mirror:
        mods = [row[::-1] for row in mods]
    for _ in range(turns):
        n = len(mods)
        mods = [[mods[n - 1 - x][y] for x in range(n)] for y in range(n)]
    return mods


def draw(mods, scale, noise=None, amount=0):
    """(grey bytearray, side): the modules with a quiet zone, `scale` pixels a module."""
    n = len(mods)
    side = (n + 2 * QUIET) * scale
    grey = bytearray(b"\xe6" * (side * side))
    for my in range(n):
        for mx in range(n):
            if mods[my][mx]:
                for dy in range(scale):
                    base = ((QUIET + my) * scale + dy) * side + (QUIET + mx) * scale
                    grey[base:base + scale] = bytes([DARK]) * scale
    if noise is not None:
        for i in range(side * side):
            grey[i] = max(0, min(255, grey[i] + (noise.next() % (2 * amount + 1)) - amount))
    return grey, side


def pack(grey, policy):
    """The grey picture as a camera would hand it over in `policy`."""
    if policy == P.EVERY_BYTE:
        return bytes(grey)
    out = bytearray(len(grey) * 2)
    junk = Noise(99)
    for i, g in enumerate(grey):
        if policy in (P.RGB565, P.RGB565_SWAPPED):
            v = ((g >> 3) << 11) | ((g >> 2) << 5) | (g >> 3)
            lo, hi = v & 0xFF, v >> 8
            if (policy == P.RGB565) == LITTLE:
                out[2 * i], out[2 * i + 1] = lo, hi
            else:
                out[2 * i], out[2 * i + 1] = hi, lo
        elif policy == P.EVEN_BYTES:
            out[2 * i], out[2 * i + 1] = g, junk.next() & 0xFF
        else:
            out[2 * i], out[2 * i + 1] = junk.next() & 0xFF, g
    return bytes(out)


def scale_for(size):
    # The larger the code, the more pixels a module it needs to read cleanly.
    return 8 if size > 100 else 6 if size > 60 else 4


def picture(case, policy=P.EVERY_BYTE, turns=0, mirror=False, noise=None, amount=0):
    name, payload, eci, size, rows = case
    mods = transform(modules_of(rows, size), turns, mirror)
    grey, side = draw(mods, scale_for(size), noise, amount)
    return pack(grey, policy), side


def decode_one(case, **kw):
    pol = kw.get("policy", P.EVERY_BYTE)
    buf, side = picture(case, **kw)
    d = qrio.QRDecoder(side, side)
    return d.decode(buf, pol)


def check(found, case, what):
    name, payload, eci, size, rows = case
    assert len(found) == 1, "%s %s: found %r" % (name, what, found)
    info = found[0]
    assert info.payload == payload, "%s %s: %r, not %r" % (name, what, info.payload, payload)
    assert info[0] is info.payload and info[1] == info.data_type
    assert info.data_type == eci, "%s %s: data_type %r, not %r" % (name, what, info.data_type, eci)
    assert type(info.payload) is bytes
    if sys.implementation.name == "micropython":
        # The repr names every field, so it checks the named tuple's layout.
        want = "(payload=%r, data_type=%r)" % (payload, eci)
        assert repr(info) == want, "%s %s: %r, not %r" % (name, what, info, want)


def t_policies():
    print("== 1. every code, every pixel format")
    for case in COMMON:
        for pname, pol, _ in POLICIES:
            check(decode_one(case, policy=pol), case, pname)
    print("%d codes x %d formats" % (len(COMMON), len(POLICIES)))


def t_turns():
    print("== 2. turned and noisy")
    n = 0
    for case in COMMON:
        for turns in (1, 2, 3):
            check(decode_one(case, turns=turns), case, "turned %d" % turns)
            n += 1
        check(decode_one(case, noise=Noise(7), amount=40), case, "noise 40")
        n += 1
    print("%d pictures" % n)


def t_limit():
    print("== 3b. the largest codes the tests prove")
    for case in FIXTURES:
        if case[0].startswith("limit_"):
            version = int(case[0][len("limit_v"):])
            assert case[3] == version * 4 + 17, "%s is not version %d" % (case[0], version)
            check(decode_one(case), case, "version %d" % version)
            print("version %d, %d bytes of payload" % (version, len(case[1])))


def t_find():
    print("== 3. find() corners")
    for case in COMMON:
        name, payload, eci, size, rows = case
        buf, side = picture(case)
        d = qrio.QRDecoder(side, side)
        found = d.find(buf)
        assert len(found) == 1, name
        f = found[0]
        s = scale_for(size)
        lo, hi = QUIET * s, (QUIET + size) * s
        assert f.size == size, (name, f.size, size)
        want = [(lo, lo), (hi, lo), (hi, hi), (lo, hi)]
        got = [(f.top_left_x, f.top_left_y), (f.top_right_x, f.top_right_y),
               (f.bottom_right_x, f.bottom_right_y), (f.bottom_left_x, f.bottom_left_y)]
        for (gx, gy), (wx, wy) in zip(got, want):
            assert abs(gx - wx) <= 2 * s and abs(gy - wy) <= 2 * s, (name, got, want)
        assert len(f) == 9
        if sys.implementation.name == "micropython":
            fields = ["%s_%s" % (c, a) for c in ("top_left", "top_right", "bottom_right", "bottom_left") for a in "xy"]
            want = ", ".join("%s=%d" % (field, getattr(f, field)) for field in fields + ["size"])
            assert repr(f) == "(%s)" % want, (name, f)
        # A turned picture keeps the corner order clockwise from the top left.
        buf, side = picture(case, turns=1)
        g = d.find(buf)[0]
        assert g.top_left_x > side // 2 and g.top_left_y < side // 2, (name, g)
    print("corners within two modules, in order")


def t_even_odd():
    print("== 4. EVEN_BYTES and ODD_BYTES")
    case = FIXTURES[2]
    buf, side = picture(case, policy=P.ODD_BYTES)
    d = qrio.QRDecoder(side, side)
    assert d.decode(buf, P.EVEN_BYTES) == [], "ODD_BYTES picture read as EVEN_BYTES"
    check(d.decode(buf, P.ODD_BYTES), case, "odd")
    buf, side = picture(case, policy=P.EVEN_BYTES)
    assert d.decode(buf, P.ODD_BYTES) == [], "EVEN_BYTES picture read as ODD_BYTES"
    check(d.decode(buf, P.EVEN_BYTES), case, "even")
    print("each layout is read only as itself")


def t_contract():
    print("== 5. the buffer")
    case = FIXTURES[3]
    for pname, pol, bpp in POLICIES:
        buf, side = picture(case, policy=pol)
        d = qrio.QRDecoder(side, side)
        before = hash(buf)
        # A longer buffer is fine and read only as far as the picture.
        check(d.decode(buf + b"\x00" * 100, pol), case, pname + " longer")
        # One byte short: IndexError, nothing decoded.
        expect_raises(IndexError, lambda: d.decode(buf[:-1], pol))
        expect_raises(IndexError, lambda: d.find(buf[:-1], pol))
        expect_raises(IndexError, lambda: d.decode(b"", pol))
        # A bytearray is read and left alone, and a memoryview at an odd address works.
        ba = bytearray(b"\x5a") + bytearray(buf)
        mv = memoryview(ba)[1:]
        check(d.decode(mv, pol), case, pname + " at an odd address")
        assert bytes(ba[1:]) == buf and hash(bytes(ba[1:])) == before, "the buffer changed"
        # The payload is a copy: overwriting the frame afterwards changes nothing.
        found = d.decode(mv, pol)
        for i in range(1, len(ba)):
            ba[i] = 0
        check(found, case, pname + " after the frame was overwritten")
        # And an empty frame decodes to nothing.
        assert d.decode(bytes(len(buf)), pol) == []
    buf, side = picture(case)
    d = qrio.QRDecoder(side, side)
    assert d.decode(buf) == d.decode(buf, P.EVERY_BYTE) == d.decode(buf, pixel_policy=P.EVERY_BYTE)
    assert d.decode(buffer=buf)[0].payload == case[1]
    assert d.find(buffer=buf) == d.find(buf)
    print("short, long, odd address, read-only, copies")


def t_arguments():
    print("== 6. arguments")
    for w, h in ((0, 10), (10, 0), (-1, 10), (10, -1), (16384, 10), (10, 16384), (16000, 16000)):
        expect_raises(ValueError, lambda: qrio.QRDecoder(w, h))
    expect_raises(TypeError, lambda: qrio.QRDecoder("a", 10))
    expect_raises(TypeError, lambda: qrio.QRDecoder(10.5, 10))
    expect_raises(TypeError, lambda: qrio.QRDecoder(10))
    # Integers beyond any C long are out of range, not a different error: a
    # float or a string is still a TypeError.
    for big in (2 ** 31, 2 ** 32 + 1, 2 ** 40, 2 ** 63, 2 ** 64, 2 ** 70, -2 ** 70):
        expect_raises(ValueError, lambda: qrio.QRDecoder(big, 10))
        expect_raises(ValueError, lambda: qrio.QRDecoder(10, big))
    wide = qrio.QRDecoder(7, 8)
    for big in (2 ** 31, 2 ** 64, 2 ** 70, -2 ** 70):
        expect_raises(ValueError, lambda: setattr(wide, "width", big))
        expect_raises(ValueError, lambda: setattr(wide, "height", big))
    expect_raises(TypeError, lambda: setattr(wide, "width", 7.5))
    expect_raises(TypeError, lambda: setattr(wide, "height", "8"))
    assert (wide.width, wide.height) == (7, 8)
    if sys.implementation.name == "cpython":
        wide_buf = bytes(7 * 8)
        for big in (2 ** 31, 2 ** 64, 2 ** 70, -2 ** 70, 1000):
            expect_raises(ValueError, lambda: wide.decode(wide_buf, big))
            expect_raises(ValueError, lambda: wide.find(wide_buf, pixel_policy=big))
        expect_raises(TypeError, lambda: wide.decode(wide_buf, 1.5))
        expect_raises(TypeError, lambda: wide.decode(wide_buf, "RGB565"))
    wide.deinit()
    d = qrio.QRDecoder(width=40, height=30)
    assert (d.width, d.height) == (40, 30)
    buf = bytes(1200)
    expect_raises(ValueError, lambda: d.decode(buf, 7))
    expect_raises(ValueError, lambda: d.decode(buf, -1))
    expect_raises(TypeError, lambda: d.decode(buf, "RGB565"))
    expect_raises(TypeError, lambda: d.decode(5))
    expect_raises(TypeError, lambda: d.decode("text"))
    expect_raises(TypeError, lambda: d.decode())
    # width and height, and a failed change leaves them alone.
    d.width = 41
    d.height = 31
    assert (d.width, d.height) == (41, 31)
    expect_raises(ValueError, lambda: setattr(d, "width", 0))
    expect_raises(ValueError, lambda: setattr(d, "height", 16384))
    expect_raises(ValueError, lambda: setattr(d, "width", 16383 * 16))
    assert (d.width, d.height) == (41, 31)
    # A decoder resized to a picture's size reads it.
    case = FIXTURES[0]
    buf, side = picture(case)
    d.width = side
    d.height = side
    check(d.decode(buf), case, "after resizing")
    d.width = side - 1
    expect_raises(IndexError, lambda: d.decode(buf[:side * (side - 1) - 1]))
    # deinit
    d.deinit()
    d.deinit()
    for call in (lambda: d.decode(buf), lambda: d.find(buf), lambda: d.width, lambda: setattr(d, "width", 5)):
        expect_raises(ValueError, call)
    with qrio.QRDecoder(side, side) as e:
        check(e.decode(buf), case, "in a with block")
    expect_raises(ValueError, lambda: e.decode(buf))
    # One side as large as allowed, the other small: the cap is on the product too.
    big = qrio.QRDecoder(16383, 4)
    assert big.decode(bytes(16383 * 4)) == []
    big.deinit()
    print("sizes, formats, types, resizing, deinit")


class Reentrant:
    """An integer whose conversion runs `action` first, as an __index__ may."""

    def __init__(self, value, action):
        self.value = value
        self.action = action

    def __index__(self):
        self.action()
        return self.value


def t_reentrant():
    if sys.implementation.name != "cpython":
        print("== 6b. reentrant conversion: CPython only")
        return
    print("== 6b. a conversion that runs Python code while the call is under way")
    case = FIXTURES[0]
    buf, side = picture(case)

    # Deinitialised under the call: a ValueError, whichever argument did it.
    for name in ("decode", "find"):
        d = qrio.QRDecoder(side, side)
        expect_raises(ValueError, lambda: getattr(d, name)(buf, Reentrant(P.EVERY_BYTE, d.deinit)))
        expect_raises(ValueError, lambda: getattr(d, name)(buf))
    d = qrio.QRDecoder(side, side)
    expect_raises(ValueError, lambda: setattr(d, "width", Reentrant(side, d.deinit)))
    d = qrio.QRDecoder(side, side)
    expect_raises(ValueError, lambda: setattr(d, "height", Reentrant(side, d.deinit)))
    # A buffer's own __buffer__ (Python 3.12 and later) is the same hook.
    if sys.version_info >= (3, 12):
        d = qrio.QRDecoder(side, side)

        class Frame:
            def __buffer__(self, flags):
                d.deinit()
                return memoryview(buf)

        expect_raises(ValueError, lambda: d.decode(Frame()))
        d = qrio.QRDecoder(side, side)
        expect_raises(ValueError, lambda: d.find(Frame()))

    # Resized under the call: the call sees the new size, not the one it
    # looked at before, and the other side of a size change is taken afterwards.
    d = qrio.QRDecoder(side, side)
    expect_raises(IndexError, lambda: d.decode(buf, Reentrant(P.EVERY_BYTE, lambda: setattr(d, "width", side + 1))))
    assert (d.width, d.height) == (side + 1, side)
    d = qrio.QRDecoder(side, side)
    d.width = Reentrant(side - 1, lambda: setattr(d, "height", side - 2))
    assert (d.width, d.height) == (side - 1, side - 2)

    # Deinitialised while the results are built: QRInfo and QRPosition are
    # ordinary classes whose __new__ can be replaced. Two codes side by side,
    # so there is a second one to build after the first.
    pair = b"".join(buf[y * side:(y + 1) * side] * 2 for y in range(side))
    for name, cls in (("decode", qrio.QRInfo), ("find", qrio.QRPosition)):
        d = qrio.QRDecoder(2 * side, side)
        assert len(getattr(d, name)(pair)) >= 2
        original = cls.__new__

        def new(klass, *args):
            d.deinit()
            return original(klass, *args)

        cls.__new__ = new
        try:
            expect_raises(ValueError, lambda: getattr(d, name)(pair))
        finally:
            cls.__new__ = original
        d = qrio.QRDecoder(side, side)
        check(d.decode(buf), case, "after the class was put back")
    print("argument conversion and result construction covered")


def t_buffer_release():
    if sys.implementation.name != "cpython" or sys.version_info < (3, 12):
        return
    print("== 6c. reentrant buffer release")
    case = FIXTURES[0]
    buf, side = picture(case)
    blank = bytes(len(buf))

    class Frame:
        def __init__(self, data, action):
            self.data = data
            self.action = action
            self.released = 0

        def __buffer__(self, flags):
            return memoryview(self.data)

        def __release_buffer__(self, view):
            self.released += 1
            self.action()

    for name in ("decode", "find"):
        d = qrio.QRDecoder(side, side)
        method = getattr(d, name)
        assert method(buf) and method(blank) == []
        # A nested scan can overwrite a nonempty or empty outer scan.
        for outer, inner in ((buf, blank), (blank, buf)):
            frame = Frame(outer, lambda: method(inner))
            expect_raises(ValueError, lambda: method(frame))
            assert frame.released == 1
            assert method(buf)
        frame = Frame(buf, lambda: setattr(d, "width", side + 1))
        expect_raises(ValueError, lambda: method(frame))
        assert frame.released == 1 and d.width == side + 1
        d.width = side
        frame = Frame(buf, d.deinit)
        expect_raises(TypeError, lambda: method(frame, "RGB565"))
        assert frame.released == 1
        d.__init__(side, side)
        frame = Frame(blank, d.deinit)
        expect_raises(ValueError, lambda: method(frame))
        assert frame.released == 1


def t_fuzz():
    print("== 7. random pictures and damaged codes")
    noise = Noise(12345)
    d = qrio.QRDecoder(64, 64)
    for i in range(60):
        buf = bytes(noise.next() & 0xFF for _ in range(64 * 64 * 2))
        for _, pol, _ in POLICIES:
            r = d.decode(buf, pol)
            assert isinstance(r, list)
            for info in r:
                assert type(info.payload) is bytes
    # A good code with bytes flipped: found or not, never a crash, and never
    # the wrong payload from a code that read.
    case = FIXTURES[2]
    buf, side = picture(case)
    d = qrio.QRDecoder(side, side)
    good = 0
    for i in range(150):
        ba = bytearray(buf)
        for _ in range(1 + i * 15):
            ba[noise.next() % len(ba)] = noise.next() & 0xFF
        for info in d.decode(ba):
            assert info.payload == case[1], "damaged code read as %r" % info.payload
            good += 1
        d.find(ba)
    print("random pictures raised nothing; %d of 150 damaged codes still read" % good)


def t_heap():
    try:
        import gc
        gc.mem_free
    except (ImportError, AttributeError):
        print("== 8. heap: not on this interpreter")
        return
    print("== 8. heap")
    case = FIXTURES[3]
    buf, side = picture(case, policy=P.RGB565)
    gc.collect()
    start = gc.mem_free()
    d = qrio.QRDecoder(side, side)
    gc.collect()
    held = start - gc.mem_free()
    check(d.decode(buf, P.RGB565), case, "after collection")
    gc.collect()
    settled = gc.mem_free()
    for _ in range(40):
        d.decode(buf, P.RGB565)
    gc.collect()
    assert gc.mem_free() >= settled - 64, "40 decodes took %d bytes" % (settled - gc.mem_free())
    d.deinit()
    gc.collect()
    back = gc.mem_free() - (start - held)
    assert gc.mem_free() >= start - 256, "deinit left %d bytes taken" % (start - gc.mem_free())
    print("a %dx%d decoder holds %d bytes; 40 decodes took 0; deinit returned them" % (side, side, held))


def t_outlives_module():
    global qrio
    if sys.implementation.name != "micropython":
        return
    print("== 9. a decoder outlives the module")
    import gc

    d = qrio.QRDecoder(40, 30)
    sys.modules.pop("qrio", None)
    del qrio
    gc.collect()
    junk = [bytearray(b"\xff" * size) for size in range(16, 1024, 16)]
    assert (d.width, d.height) == (40, 30)
    d.deinit()
    import qrio


def t_shadowed_builtins():
    print("== 10. caller globals shadow builtins")
    decoder = qrio.QRDecoder(21, 21)
    pixels = bytes(21 * 21)
    builtin_type_error = TypeError
    builtin_value_error = ValueError
    errors = []
    # Native methods see the calling module's globals.
    scope = globals()
    scope["float"] = int
    scope["TypeError"] = builtin_value_error
    scope["ValueError"] = builtin_type_error
    try:
        for policy in (2.5, -1):
            try:
                decoder.decode(pixels, policy)
            except Exception as exc:
                errors.append(type(exc))
    finally:
        del scope["float"]
        del scope["TypeError"]
        del scope["ValueError"]
        decoder.deinit()
    assert errors == [builtin_type_error, builtin_value_error], errors


def main():
    t0 = time.time()
    assert FIXTURES, "run make_fixtures.py"
    t_policies()
    t_turns()
    t_find()
    t_limit()
    t_even_odd()
    t_contract()
    t_arguments()
    t_reentrant()
    t_buffer_release()
    t_fuzz()
    t_heap()
    t_outlives_module()
    t_shadowed_builtins()
    print("qrio tests passed, %.1f s" % (time.time() - t0))


main()
