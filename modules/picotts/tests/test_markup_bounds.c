// SPDX-FileCopyrightText: 2026 PyDevices
//
// SPDX-License-Identifier: MIT

#include <assert.h>
#include <stdio.h>
#include <string.h>

// The tokenizer helpers are private. Check them with isolated state so the
// tests can assert the exact boundaries without inferring them from speech.
#include "../third_party/svox/picotok.c"

static void test_tag_name(void) {
    tok_subobj_t tok = {0};
    const size_t last = sizeof(tok.markupTagName) - 1;
    tok.strPos = last - 1;

    tok_appendMarkupTagName(&tok, 'x');
    assert(tok.markupState == MSInmarkupTagName);
    assert(tok.strPos == last);
    assert(tok.markupTagName[last - 1] == 'x' && tok.markupTagName[last] == 0);

    tok_appendMarkupTagName(&tok, 'y');
    assert(tok.markupState == MSError && tok.markupTagErr == MEIdent);
    assert(tok.strPos == last);
    assert(tok.markupTagName[last - 1] == 'x' && tok.markupTagName[last] == 0);
}

static void test_attribute_name(void) {
    tok_subobj_t tok = {0};
    tok.nrMarkupParams = MAX_NR_MARKUP_PARAMS - 1;
    picoos_uchar *name = tok.markupParams[tok.nrMarkupParams].paramId;
    memcpy(name, "FILE", sizeof("FILE"));
    tok_finishMarkupAttrName(&tok);
    assert(tok.isFileAttr);
    assert(strcmp((char *)name, "file") == 0);

    tok.nrMarkupParams = MAX_NR_MARKUP_PARAMS;
    tok_finishMarkupAttrName(&tok);
    assert(!tok.isFileAttr);
    assert(strcmp((char *)name, "file") == 0);
}

static void test_attribute_value(void) {
    MarkupParams params = {0};
    picoos_uchar key[] = "mode";
    picoos_uchar value[8];
    picoos_bool found;
    memcpy(params[0].paramId, key, sizeof(key));
    memcpy(params[0].paramVal, "fast", sizeof("fast"));

    tok_getParamStrVal(params, key, value, 5, &found);
    assert(found && strcmp((char *)value, "fast") == 0);

    // Constrain the usable prefix and check a sentinel in the backing array.
    value[4] = '!';
    tok_getParamStrVal(params, key, value, 4, &found);
    assert(!found && value[0] == 0 && value[4] == '!');
}

int main(void) {
    test_tag_name();
    test_attribute_name();
    test_attribute_value();
    puts("markup bounds: OK");
    return 0;
}
